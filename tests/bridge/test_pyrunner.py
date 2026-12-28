"""Tests for the bridge PyRunner: its command must survive O.save()/O.load()
in a yade session that never imported the bridge, the bridge must recognise
(and heal) the engine written by older bridge versions, and O.engines must
not show it."""

import logging
import sys
import types

import pytest
from yade_mcp_bridge import start
from yade_mcp_bridge.execution.termination import CycleInterrupt
from yade_mcp_bridge.runtime import pyrunner
from yade_mcp_bridge.runtime.pyrunner import (
    _PYRUNNER_COMMAND,
    installPyrunner,
    isBridgePyrunnerCommand,
)
from yade_mcp_bridge.runtime.signals import (
    clearCurrentTask,
    clearInterrupt,
    holdSim,
    requestInterrupt,
    setCurrentTask,
    snippetHoldsSim,
)

# Command string written by bridge <= 0.10.0 into saved scenes.
LEGACY_COMMAND = "_mcpPyrunnerTick()  # mcp bridge: DO NOT MODIFY"


class FakeEngine:
    def __init__(self, command=None, iterPeriod=1, realPeriod=0, dead=False):
        if command is not None:
            self.command = command
        self.iterPeriod = iterPeriod
        self.realPeriod = realPeriod
        self.dead = dead


class _Wrapper:
    """Fresh Python wrapper around a C++-owned engine, like the one boost.python
    hands out on every O.engines access for engines created by O.load()."""

    def __init__(self, target):
        object.__setattr__(self, "_target", target)

    def __getattr__(self, name):
        return getattr(self._target, name)

    def __setattr__(self, name, value):
        setattr(self._target, name, value)


class FakeOmega:
    def __init__(self):
        self._engines = []  # what the scene holds
        self._subStep = -1
        self.iter = 0
        self.stopAtIter = -1
        self.duringRun = None  # called inside run(), as the engines are
        self.runCalls = 0
        self.calls = []

    @property
    def engines(self):
        """engines doc"""
        return [_Wrapper(e) for e in self._engines]

    @engines.setter
    def engines(self, value):
        self._engines = [getattr(e, "_target", e) for e in value]

    @property
    def _currEngines(self):
        return [_Wrapper(e) for e in self._engines]

    @property
    def subStep(self):
        """subStep doc"""
        return self._subStep

    def run(self, *args, **kwargs):
        """run doc"""
        self.runCalls += 1
        if self.duringRun is not None:
            self.duringRun()

    def pause(self):
        self.calls.append("pause")

    def reset(self):
        """reset doc"""
        self.calls.append("reset")

    def resetAllScenes(self):
        """resetAllScenes doc"""
        self.calls.append("resetAllScenes")

    def load(self, fileName, quiet=False):
        """load doc"""
        self.calls.append("load")

    def wait(self):
        """wait doc"""
        self.calls.append("wait")


def commands(omega):
    """The engines the scene holds."""
    return [getattr(e, "command", type(e).__name__) for e in omega._engines]


def shown(omega):
    """The engines O.engines shows."""
    return [getattr(e, "command", type(e._target).__name__) for e in omega.engines]


@pytest.fixture
def fake_yade(monkeypatch):
    module = types.ModuleType("yade")
    module.O = FakeOmega()
    module.PyRunner = FakeEngine
    monkeypatch.setitem(sys.modules, "yade", module)
    # installPyrunner binds the tick into __main__; keep the test's __main__ clean.
    monkeypatch.setitem(sys.modules, "__main__", types.ModuleType("__main__"))
    # installPyrunner replaces properties of the class; put the fake's own back afterwards.
    for name in ("engines", "subStep"):
        monkeypatch.setattr(FakeOmega, name, FakeOmega.__dict__[name])
    monkeypatch.setattr(pyrunner, "_yadeProperties", {})
    yield module.O


class TestCommandString:
    def test_noop_without_the_bridge(self):
        """Loaded in a plain yade session (no tick in __main__), the command
        must run silently: that is what O.load() + O.run() does to a scene
        saved under the bridge."""
        namespace = {}
        exec(_PYRUNNER_COMMAND, namespace)  # PyRunner exec()s in __main__.__dict__

    def test_calls_the_tick_when_bound(self):
        calls = []
        namespace = {pyrunner._TICK_NAME: lambda: calls.append(1)}
        exec(_PYRUNNER_COMMAND, namespace)
        assert calls == [1]

    def test_single_line(self):
        # PyRunner.command is one statement; the trailing comment must not
        # break it into a second line.
        assert "\n" not in _PYRUNNER_COMMAND

    def test_identifies_current_and_legacy_forms(self):
        assert isBridgePyrunnerCommand(_PYRUNNER_COMMAND)
        assert isBridgePyrunnerCommand(LEGACY_COMMAND)
        assert not isBridgePyrunnerCommand("myRecorder()")
        assert not isBridgePyrunnerCommand(None)


class TestInstall:
    def test_injects_at_front(self, fake_yade):
        fake_yade.engines = [FakeEngine("userTick()")]
        assert installPyrunner(logging.getLogger("test"))
        assert commands(fake_yade) == [_PYRUNNER_COMMAND, "userTick()"]

    def test_heals_legacy_engine_without_duplicating(self, fake_yade):
        """A scene saved by an older bridge carries the legacy command. On
        install it is recognised as ours and rewritten, not added twice."""
        legacy = FakeEngine(LEGACY_COMMAND, iterPeriod=5, dead=True)
        fake_yade.engines = [FakeEngine("userTick()"), legacy]
        installPyrunner(logging.getLogger("test"))
        assert commands(fake_yade) == [_PYRUNNER_COMMAND, "userTick()"]
        assert fake_yade._engines[0] is legacy
        assert (legacy.realPeriod, legacy.iterPeriod, legacy.dead) == (0.05, 0, False)

    def test_loaded_scene_is_not_duplicated_on_run(self, fake_yade):
        """Regression: with wrapper-per-access engines (O.load), identity
        comparison never matched and every O.run() added another PyRunner."""
        installPyrunner(logging.getLogger("test"))
        fake_yade._engines = [FakeEngine(_PYRUNNER_COMMAND), FakeEngine()]  # as O.load leaves it
        for _ in range(3):
            fake_yade.run(10, True)
        assert commands(fake_yade) == [_PYRUNNER_COMMAND, "FakeEngine"]

    def test_dedupes_extra_bridge_pyrunners(self, fake_yade):
        installPyrunner(logging.getLogger("test"))
        fake_yade._engines = [FakeEngine(), FakeEngine(_PYRUNNER_COMMAND), FakeEngine(LEGACY_COMMAND)]
        fake_yade.run(10, True)
        assert commands(fake_yade) == [_PYRUNNER_COMMAND, "FakeEngine"]

    def test_run_hook_reinjects_after_load(self, fake_yade):
        installPyrunner(logging.getLogger("test"))
        fake_yade._engines = [FakeEngine("userTick()")]  # as O.load leaves a scene saved without the bridge
        fake_yade.run(100, True)
        assert fake_yade.runCalls == 1
        assert commands(fake_yade) == [_PYRUNNER_COMMAND, "userTick()"]

    def test_binds_tick_into_main(self, fake_yade):
        installPyrunner(logging.getLogger("test"))
        assert callable(getattr(sys.modules["__main__"], pyrunner._TICK_NAME))


class TestHiddenFromEngines:
    """O.engines[3] must be the same engine with the bridge as without it."""

    def test_engines_does_not_show_it(self, fake_yade):
        fake_yade.engines = [FakeEngine("first()"), FakeEngine("second()")]
        installPyrunner(logging.getLogger("test"))
        assert shown(fake_yade) == ["first()", "second()"]
        assert fake_yade.engines[1].command == "second()"
        assert commands(fake_yade) == [_PYRUNNER_COMMAND, "first()", "second()"]

    def test_assignment_keeps_it_in_front(self, fake_yade):
        # Without it, a script that assigns O.engines while it runs could no longer be interrupted.
        installPyrunner(logging.getLogger("test"))
        ours = fake_yade._engines[0]
        fake_yade.engines = [FakeEngine("userTick()")]  # as a user script would
        assert commands(fake_yade) == [_PYRUNNER_COMMAND, "userTick()"]
        assert fake_yade._engines[0] is ours
        fake_yade.engines = fake_yade.engines + [FakeEngine("another()")]
        assert commands(fake_yade) == [_PYRUNNER_COMMAND, "userTick()", "another()"]
        assert fake_yade._engines[0] is ours

    def test_assignment_adds_it_after_reset(self, fake_yade):
        installPyrunner(logging.getLogger("test"))
        fake_yade._engines = []  # as O.reset() leaves it
        fake_yade.engines = [FakeEngine("userTick()")]
        assert commands(fake_yade) == [_PYRUNNER_COMMAND, "userTick()"]

    def test_loaded_scene_hides_it_before_the_next_run(self, fake_yade):
        installPyrunner(logging.getLogger("test"))
        fake_yade._engines = [FakeEngine(LEGACY_COMMAND), FakeEngine("userTick()")]  # as O.load leaves it
        assert shown(fake_yade) == ["userTick()"]

    def test_every_omega_hides_it(self, fake_yade):
        # A script may make its own Omega(); in YADE all of them show one scene.
        installPyrunner(logging.getLogger("test"))
        other = FakeOmega()
        other._engines = fake_yade._engines + [FakeEngine("userTick()")]
        assert shown(other) == ["userTick()"]

    @pytest.mark.parametrize("held, seen", [(-1, -1), (0, 0), (1, 0), (2, 1), (3, 2)])
    def test_sub_step_does_not_count_it(self, fake_yade, held, seen):
        installPyrunner(logging.getLogger("test"))
        fake_yade.engines = [FakeEngine("first()"), FakeEngine("second()")]
        fake_yade._subStep = held
        assert fake_yade.subStep == seen

    @pytest.mark.parametrize("name", ["engines", "subStep"])
    def test_doc_of_a_replaced_property_is_yades(self, fake_yade, name):
        installPyrunner(logging.getLogger("test"))
        assert getattr(FakeOmega, name).__doc__ == f"{name} doc"

    def test_second_install_keeps_yades_properties(self, fake_yade):
        own = FakeOmega.__dict__["engines"]
        installPyrunner(logging.getLogger("test"))
        installPyrunner(logging.getLogger("test"))
        assert pyrunner._yadeProperties["engines"] is own
        fake_yade.engines = [FakeEngine("userTick()")]
        assert commands(fake_yade) == [_PYRUNNER_COMMAND, "userTick()"]


class TestPeriods:
    def test_default_is_wall_clock_time_only(self, fake_yade):
        installPyrunner(logging.getLogger("test"))
        ours = fake_yade._engines[0]
        assert (ours.realPeriod, ours.iterPeriod) == (0.05, 0)

    def test_engine_gets_both_periods(self, fake_yade):
        installPyrunner(logging.getLogger("test"), realPeriod=0.2, iterPeriod=10)
        ours = fake_yade._engines[0]
        assert (ours.realPeriod, ours.iterPeriod) == (0.2, 10)

    def test_run_hook_reinjects_with_the_periods(self, fake_yade):
        installPyrunner(logging.getLogger("test"), realPeriod=0.2, iterPeriod=10)
        fake_yade._engines = []  # as O.reset() leaves it
        fake_yade.run(10, True)
        ours = fake_yade._engines[0]
        assert (ours.realPeriod, ours.iterPeriod) == (0.2, 10)

    def test_run_hook_restores_changed_periods(self, fake_yade):
        installPyrunner(logging.getLogger("test"), realPeriod=0.2, iterPeriod=10)
        ours = fake_yade._engines[0]
        ours.realPeriod, ours.iterPeriod = 0, 1
        fake_yade.run(10, True)
        assert (ours.realPeriod, ours.iterPeriod) == (0.2, 10)

    def test_second_install_changes_the_periods_of_the_run_hook(self, fake_yade):
        # O.run() is hooked once; the hook must not keep the first periods.
        installPyrunner(logging.getLogger("test"))
        installPyrunner(logging.getLogger("test"), realPeriod=0.5, iterPeriod=100)
        fake_yade._engines = []
        fake_yade.run(10, True)
        ours = fake_yade._engines[0]
        assert (ours.realPeriod, ours.iterPeriod) == (0.5, 100)

    @pytest.mark.parametrize("realPeriod", [0, -0.05, 1.5])
    def test_start_refuses_a_real_period_out_of_range(self, realPeriod):
        with pytest.raises(ValueError, match="realPeriod"):
            start(realPeriod=realPeriod)

    @pytest.mark.parametrize("iterPeriod", [-1, 2.5])
    def test_start_refuses_a_bad_iter_period(self, iterPeriod):
        with pytest.raises(ValueError, match="iterPeriod"):
            start(iterPeriod=iterPeriod)


class TestInterrupt:
    """The bridge PyRunner ends the run of a task that was asked to stop."""

    @pytest.fixture
    def tick(self, fake_yade):
        installPyrunner(logging.getLogger("test"))
        setCurrentTask("t1")
        yield getattr(sys.modules["__main__"], pyrunner._TICK_NAME)
        clearCurrentTask()
        clearInterrupt("t1")

    def test_ends_the_run_after_the_current_step(self, fake_yade, tick):
        # Not O.pause(): after it O.run(wait=True) returns while the step is still computed.
        fake_yade.iter = 41
        requestInterrupt("t1")
        tick()
        assert fake_yade.stopAtIter == 42
        assert fake_yade.calls == []

    def test_leaves_the_run_alone_without_a_request(self, fake_yade, tick):
        fake_yade.iter = 41
        tick()
        assert fake_yade.stopAtIter == -1

    def test_run_hook_raises_once_the_run_has_ended(self, fake_yade, tick):
        requestInterrupt("t1")
        fake_yade.duringRun = tick
        with pytest.raises(CycleInterrupt):
            fake_yade.run(100, True)
        fake_yade.duringRun = None
        clearInterrupt("t1")
        fake_yade.run(100, True)  # the next run is not interrupted

    def test_run_hook_waits_for_a_run_that_does_not_wait(self, fake_yade, tick):
        # O.run(wait=False) returns while the last step is still computed.
        requestInterrupt("t1")
        fake_yade.duringRun = tick
        with pytest.raises(CycleInterrupt):
            fake_yade.run(100)
        assert fake_yade.calls == ["wait"]


class TestHooksKeepTheDocs:
    @pytest.mark.parametrize("name", ["run", "reset", "resetAllScenes", "load", "wait"])
    def test_doc_of_a_hooked_method_is_yades(self, fake_yade, name):
        """An agent reads O.run.__doc__ to learn the arguments."""
        installPyrunner(logging.getLogger("test"))
        hooked = getattr(fake_yade, name)
        assert hooked._mcp_hooked
        assert hooked.__doc__ == f"{name} doc"

    @pytest.mark.parametrize("name", ["run", "reset", "resetAllScenes", "load", "wait"])
    def test_name_of_a_hooked_method_is_yades(self, fake_yade, name):
        """help(O.run) titles the page with the function's name."""
        installPyrunner(logging.getLogger("test"))
        hooked = getattr(fake_yade, name)
        assert hooked.__name__ == name
        assert hooked.__qualname__ == f"Omega.{name}"


class TestHooksWhileHolding:
    """A snippet that holds the cycle must not wait for that cycle to stop:
    O.reset() under a hold froze the whole bridge (the cycle waits for the
    snippet, the reset waits for the cycle, with the GIL held)."""

    @pytest.mark.parametrize("call", [lambda o: o.reset(), lambda o: o.load("x.yade"), lambda o: o.wait()])
    def test_refused_while_holding(self, fake_yade, call):
        installPyrunner(logging.getLogger("test"))
        with holdSim(acquireTimeoutS=0.01), pytest.raises(RuntimeError, match=r"refused.*yade_interrupt_task"):
            call(fake_yade)
        assert fake_yade.calls == []  # never reached the engine

    def test_error_names_the_call(self, fake_yade):
        installPyrunner(logging.getLogger("test"))
        with holdSim(acquireTimeoutS=0.01), pytest.raises(RuntimeError, match=r"^O\.reset\(\) refused"):
            fake_yade.reset()

    def test_passes_through_without_a_hold(self, fake_yade):
        installPyrunner(logging.getLogger("test"))
        fake_yade.reset()
        fake_yade.load("x.yade", quiet=True)
        fake_yade.wait()
        fake_yade.pause()
        assert fake_yade.calls == ["resetAllScenes", "reset", "load", "wait", "pause"]

    def test_reset_stops_the_simulation_without_the_gil_first(self, fake_yade):
        # O.resetAllScenes() waits for the running step with the GIL released;
        # O.reset() itself keeps it, which deadlocks against any PyRunner.
        installPyrunner(logging.getLogger("test"))
        fake_yade.reset()
        fake_yade.resetAllScenes()
        assert fake_yade.calls == ["resetAllScenes", "reset", "resetAllScenes"]

    def test_pause_keeps_the_hold(self, fake_yade):
        # O.pause() does not wait, so it goes through; the hold stays until
        # the snippet ends, and an O.reset() after it is still refused.
        installPyrunner(logging.getLogger("test"))
        with holdSim(acquireTimeoutS=0.01):
            fake_yade.pause()
            assert snippetHoldsSim()
            with pytest.raises(RuntimeError, match=r"^O\.reset\(\) refused"):
                fake_yade.reset()
        assert fake_yade.calls == ["pause"]

    def test_second_install_does_not_stack_hooks(self, fake_yade):
        installPyrunner(logging.getLogger("test"))
        hooked = fake_yade.reset
        installPyrunner(logging.getLogger("test"))
        assert fake_yade.reset is hooked

    def test_skips_methods_this_yade_lacks(self, fake_yade):
        installPyrunner(logging.getLogger("test"))
        assert not hasattr(fake_yade, "stringToScene")
