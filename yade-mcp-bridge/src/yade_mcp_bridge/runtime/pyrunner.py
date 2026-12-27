# encoding: utf-8
# 2026 © Yusong Han <yusong.han.652@gmail.com>
"""The bridge's PyRunner engine: periodic checks while a simulation runs.

Registered in ``O.engines`` so that, while a task runs, YADE calls back
into Python periodically to check:

1. whether the running task was asked to interrupt;
2. whether an execute_code snippet wants to hold the cycle for a consistent
   snapshot.

A hook around ``O.run()`` keeps the engine installed, re-injecting it before
every run so it survives ``O.reset()`` and user scripts that reassign
``O.engines``. Further hooks keep a snippet that holds the cycle from waiting
on that same cycle (``O.reset()``, ``O.load()``, ...).
"""

from .backgroundRun import isBackgroundRun, markBackgroundRun

# The bridge PyRunner runs every ``realPeriod`` seconds of wall-clock time or
# every ``iterPeriod`` steps (0 = off), whichever comes first. Set by start().
DEFAULT_REAL_PERIOD = 0.05
MAX_REAL_PERIOD = 1.0  # execute_code and interrupt_task wait 2 s for the next check
_periods = {"realPeriod": DEFAULT_REAL_PERIOD, "iterPeriod": 0}

# Identify the MCP bridge PyRunner by its command string, not an engine label —
# auto-injected labels break outside __main__ (e.g. inside %run).
_TICK_NAME = "_mcpPyrunnerTick"

# O.save() writes this engine into the scene, so the command must be a no-op without the bridge.
_PYRUNNER_COMMAND = (
    f'globals().get("{_TICK_NAME}", lambda: None)()'
    "  # yade-mcp bridge tick: a no-op without the bridge; re-added before every O.run()"
)

# Omega methods that wait for the running simulation to stop before they act.
# Refused in a snippet that is holding that simulation.
_REFUSED_WHILE_HOLDING = (
    "reset",
    "resetThisScene",
    "resetCurrentScene",
    "resetAllScenes",
    "load",
    "loadTmp",
    "reload",
    "stringToScene",
    "wait",
)


def isBridgePyrunnerCommand(command):
    """True for the bridge PyRunner's command, in any bridge version's form."""
    return isinstance(command, str) and _TICK_NAME in command


def installPyrunner(logger, realPeriod=DEFAULT_REAL_PERIOD, iterPeriod=0):
    """Install the interrupt/snapshot PyRunner at ``O.engines[0]`` and hook
    ``O.run()`` to re-inject it. Returns True on success."""
    try:
        from yade import O, PyRunner
    except ImportError:
        logger.warning("PyRunner not available, interrupt checking during simulation disabled")
        return False

    import sys as _sys

    from ..execution.termination import CycleInterrupt
    from .signals import (
        getCurrentTask,
        holdIfWanted,
        isTaskInterruptRequested,
        snippetHoldsSim,
    )

    # Kept in the module: the O.run() hook is installed once and has to see the
    # periods of the latest start().
    _periods.update(realPeriod=realPeriod, iterPeriod=iterPeriod)

    # Flag checked after O.run() returns
    _interruptTriggered = {"value": False}

    def _mcpPyrunnerTick():
        # Never raise on the sim thread (→ C++ FATAL). Set a flag + O.pause();
        # the O.run() hook raises CycleInterrupt to interrupt the task once
        # O.run() returns.
        taskId = getCurrentTask()
        if taskId and isTaskInterruptRequested(taskId):
            _interruptTriggered["value"] = True
            try:
                O.pause()
            except Exception:
                pass
        # Cooperative hold point. If an execute_code snippet has asked for
        # a consistent snapshot, hold here (GIL released) at this engine
        # boundary until it releases — see signals.holdSim.
        holdIfWanted()

    def _ensureTickInMain():
        # PyRunner resolves its command name against the live __main__, which
        # %run can swap mid-run; (re-)bind the tick into whatever is __main__ now.
        mainMod = _sys.modules.get("__main__")
        if mainMod is not None and getattr(mainMod, _TICK_NAME, None) is not _mcpPyrunnerTick:
            setattr(mainMod, _TICK_NAME, _mcpPyrunnerTick)

    _ensureTickInMain()

    def _makePyrunner():
        """Build the bridge's PyRunner engine."""
        return PyRunner(command=_PYRUNNER_COMMAND, dead=False, **_periods)

    def _isOurs(engine):
        return isBridgePyrunnerCommand(getattr(engine, "command", None))

    def _normalizePyrunner():
        """Ensure exactly one MCP bridge PyRunner is present, live, and at
        O.engines[0], restoring it if a user script wiped, disabled, moved or
        duplicated it."""
        engines = list(O.engines)
        ours = [e for e in engines if _isOurs(e)]
        others = [e for e in engines if not _isOurs(e)]

        if not ours:
            # Wiped (O.reset() or a user reassigned O.engines) — re-add at front.
            try:
                # O.engines += [LLM()] # Yet another engine!
                O.engines = [_makePyrunner()] + others
                logger.debug("PyRunner auto-injected at O.engines[0] before O.run()")
            except Exception as e:
                logger.warning(f"PyRunner auto-injection failed: {e}")
            return

        pyrunner = ours[0]

        # Restore config in case a user script changed it (e.g. a negative index
        # landing on the engine at O.engines[0]).
        try:
            if (
                pyrunner.realPeriod != _periods["realPeriod"]
                or pyrunner.iterPeriod != _periods["iterPeriod"]
                or pyrunner.dead
            ):
                logger.debug("MCP bridge PyRunner periods/dead changed; restoring")
                pyrunner.realPeriod = _periods["realPeriod"]
                pyrunner.iterPeriod = _periods["iterPeriod"]
                pyrunner.dead = False
            if pyrunner.command != _PYRUNNER_COMMAND:
                logger.debug("MCP bridge PyRunner command from an older bridge; rewriting")
                pyrunner.command = _PYRUNNER_COMMAND
        except Exception as e:
            logger.warning(f"Failed to normalize PyRunner config: {e}")

        # Move back to index 0 if a user script pushed it out of front; drop extra copies.
        try:
            if len(ours) > 1 or not _isOurs(engines[0]):
                O.engines = [pyrunner] + others
        except Exception as e:
            logger.warning(f"Failed to move PyRunner to front: {e}")

    # Hook O.run() to auto-inject PyRunner before each simulation run.
    # This handles O.reset() clearing engines — the MCP bridge PyRunner gets
    # re-added transparently before simulation starts.
    # Guard against double-hooking if start() is called multiple times.
    if not getattr(O.run, "_mcp_hooked", False):
        _originalRun = O.run

        def _hookedRun(*args, **kwargs):
            # While a task runs, an execute_code snippet holds the cycle
            # frozen; an O.run() inside that snippet is refused here. The
            # task's own O.run (on its own thread, never holds) is unaffected.
            if snippetHoldsSim():
                raise RuntimeError(
                    "O.run() refused: execute_code is holding the simulation "
                    "cycle frozen for a consistent read/edit, so it must not "
                    "drive the cycle at the same time. Use yade_execute_task "
                    "for simulation runs."
                )
            _ensureTickInMain()
            _normalizePyrunner()
            _interruptTriggered["value"] = False
            result = _originalRun(*args, **kwargs)
            # A wait=False run returns before its cycling finishes; flag it so
            # the task waits for it before reporting (wait=True already has).
            markBackgroundRun(isBackgroundRun(args, kwargs))
            # After O.run() returns (possibly due to O.pause() from interrupt),
            # check if interrupt was the reason and raise at Python level.
            if _interruptTriggered["value"]:
                _interruptTriggered["value"] = False
                raise CycleInterrupt("Interrupted by MCP bridge")
            return result

        _hookedRun.__doc__ = _originalRun.__doc__
        _hookedRun.__name__ = "run"
        _hookedRun.__qualname__ = "Omega.run"
        _hookedRun._mcp_hooked = True
        O.run = _hookedRun

    # A snippet holding the cycle must not wait for that cycle to stop: the
    # cycle is waiting for the snippet.
    def _refuseWhileHolding(name, before=None):
        original = getattr(O, name, None)
        if original is None or getattr(original, "_mcp_hooked", False):
            return

        def _hooked(*args, **kwargs):
            if snippetHoldsSim():
                raise RuntimeError(
                    f"O.{name}() refused: execute_code is holding the running "
                    f"simulation frozen for a consistent read/edit, and O.{name}() "
                    "waits for that simulation to stop. Stop it first — "
                    "yade_interrupt_task for a task, O.pause() for a run started at "
                    f"the console — then call O.{name}() in a new execute_code."
                )
            if before is not None:
                before()
            return original(*args, **kwargs)

        _hooked.__doc__ = original.__doc__
        _hooked.__name__ = name
        _hooked.__qualname__ = f"Omega.{name}"
        _hooked._mcp_hooked = True
        setattr(O, name, _hooked)

    # O.reset() waits for the running step with the GIL held, and that step
    # needs the GIL for its PyRunners (ours among them): a deadlock for
    # any caller, the console included. O.resetAllScenes() does the same wait
    # with the GIL released and resets nothing O.reset() would keep, so it goes
    # first.
    _stopWithoutGil = getattr(O, "resetAllScenes", None)

    for _name in _REFUSED_WHILE_HOLDING:
        _refuseWhileHolding(_name, before=_stopWithoutGil if _name == "reset" else None)

    try:
        # Idempotent inject: add-if-missing (a second installPyrunner won't
        # duplicate the engine), then restore config and move to front.
        _normalizePyrunner()
        logger.info(
            f"PyRunner installed at O.engines[0] (realPeriod={realPeriod}, iterPeriod={iterPeriod}) — interrupt check"
        )
        return True
    except Exception as e:
        logger.warning(f"Failed to install PyRunner: {e}")
        return False
