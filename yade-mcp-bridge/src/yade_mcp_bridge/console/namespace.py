# encoding: utf-8
# 2026 © Yusong Han <yusong.han.652@gmail.com>
"""Keep the names assigned in the console and ``__main__`` the same.

YADE starts its console inside a function. The embedded IPython shell then
reads names from ``__main__`` but stores what the user assigns in a namespace
of its own, where snippets, tasks and ``PyRunner`` commands (all run in
``__main__``) do not see it; a name that exists on both sides is read from
the console's side by the console and from ``__main__`` by everything else.

After each console cell the names the cell assigned or deleted are carried
over to ``__main__``. Before each cell the console takes over what happened
to those names in ``__main__`` in the meantime. The shell itself is left as
IPython set it up.
"""

import logging

logger = logging.getLogger("MCP-Bridge")

_MISSING = object()

# execute_code and tasks hand their return value back in this name and remove
# it from __main__ before every run, so it is not one name with the console's.
_RETURN_NAME = "result"


def _staysInConsole(name):
    """True for a name that is not carried over: ``result``, and module
    attributes such as ``__doc__`` that ``%run`` leaves in the console."""
    return name == _RETURN_NAME or (name.startswith("__") and name.endswith("__"))


class NamespaceSync:
    """Carries console assignments to ``target`` and its changes back.

    ``shell`` is the IPython shell; ``target`` is the dict snippets and tasks
    run in (``__main__.__dict__`` when not given).
    """

    def __init__(self, shell, target=None):
        if target is None:
            import __main__

            target = __main__.__dict__
        self._shell = shell
        self._target = target
        # Console namespace as it was when the running cell started.
        self._before = None
        # Names carried over to the target, with the object each one had then.
        self._carried = {}

    def beforeCell(self, *_args):
        """Take over what snippets and tasks did to the carried names, then note the state."""
        try:
            ns = self._shell.user_ns
            self._before = None
            if ns is self._target:
                return  # the shell already works in the target namespace
            for name, value in list(self._carried.items()):
                if ns.get(name, _MISSING) is not value:
                    # Changed on the console's side outside a cell we saw: no longer ours to follow.
                    del self._carried[name]
                elif name not in self._target:
                    del ns[name]
                    del self._carried[name]
                elif self._target[name] is not value:
                    ns[name] = self._carried[name] = self._target[name]
            self._before = dict(ns)
        except Exception as e:
            logger.error("Console namespace sync failed before a cell: %s", e)

    def afterCell(self, *_args):
        """Carry over the names the cell assigned or deleted."""
        try:
            before, self._before = self._before, None
            if before is None:
                return  # hooks were installed while this cell ran
            ns = self._shell.user_ns
            hidden = getattr(self._shell, "user_ns_hidden", None)
            if not isinstance(hidden, dict):
                hidden = {}
            for name, value in list(ns.items()):
                if before.get(name, _MISSING) is value:
                    continue  # the cell left it alone
                if hidden.get(name, _MISSING) is value:
                    continue  # IPython's own: In, Out, _, _i, _5, ...
                if _staysInConsole(name):
                    continue
                self._target[name] = self._carried[name] = value
            for name in before:
                if name not in ns and name in self._carried:
                    if self._target.get(name, _MISSING) is self._carried[name]:
                        del self._target[name]
                    del self._carried[name]
        except Exception as e:
            logger.error("Console namespace sync failed after a cell: %s", e)
