"""Tests for NamespaceSync: console assignments reach __main__ and its changes come back."""

import pytest
from yade_mcp_bridge.console.namespace import NamespaceSync


class Console:
    """An embedded shell as YADE has it: reads fall through to main, assignments stay local."""

    def __init__(self):
        self.main = {"__name__": "__main__", "O": object()}
        self.user_ns = {"gui": "qt5"}  # locals of the function that started the shell
        self.user_ns_hidden = {}
        self.sync = NamespaceSync(self, target=self.main)
        self._count = 0

    def run(self, code):
        """Run one cell the way IPython does, with the hooks around it."""
        self.sync.beforeCell()
        self._count += 1
        own = {"_i": code, f"_i{self._count}": code}  # what IPython stores per cell
        self.user_ns.update(own)
        self.user_ns_hidden.update(own)
        try:
            exec(code, self.main, self.user_ns)
        finally:
            self.sync.afterCell()

    def snippet(self, code):
        """Run code the way execute_code and tasks do."""
        exec(code, self.main, self.main)


@pytest.fixture
def console():
    return Console()


class TestConsoleToMain:
    def test_assignment_is_visible_to_a_snippet(self, console):
        console.run("a = 123")

        assert console.main["a"] == 123

    def test_reassignment_replaces_the_value_a_snippet_set(self, console):
        console.snippet("shared = 1")
        console.run("shared = 2")

        assert console.main["shared"] == 2

    def test_function_defined_in_the_console_reads_a_console_variable(self, console):
        console.run("a = 123")
        console.run("def probe():\n    return a")
        console.run("got = probe()")

        assert console.main["got"] == 123

    def test_del_removes_the_name_from_main(self, console):
        console.run("a = 1")
        console.run("del a")

        assert "a" not in console.main

    def test_del_leaves_a_value_that_a_snippet_set_since(self, console):
        console.run("a = 1")
        console.snippet("a = 2")
        console.sync.beforeCell()  # console takes over a = 2
        del console.user_ns["a"]
        console.main["a"] = 3  # a task rebinds it while the cell runs
        console.sync.afterCell()

        assert console.main["a"] == 3

    def test_names_of_the_cell_survive_an_error_in_it(self, console):
        with pytest.raises(ZeroDivisionError):
            console.run("a = 1\nb = 1 / 0")

        assert console.main["a"] == 1

    def test_ipython_own_names_stay_in_the_console(self, console):
        console.run("a = 1")

        assert "_i" not in console.main
        assert "_i1" not in console.main

    def test_names_the_cell_did_not_touch_stay_in_the_console(self, console):
        console.run("a = 1")

        assert "gui" not in console.main

    def test_underscore_name_of_the_user_is_carried(self, console):
        console.run("_tmp = 5")

        assert console.main["_tmp"] == 5


class TestNamesThatStayInTheConsole:
    def test_result_of_the_user_survives_a_snippet(self, console):
        # execute_code removes "result" from __main__ before every run.
        console.run("result = 'of the user'")
        console.main.pop("result", None)
        console.snippet("print('an unrelated call')")
        console.run("seen = result")

        assert console.user_ns["seen"] == "of the user"

    def test_result_of_a_snippet_does_not_replace_the_users(self, console):
        console.run("result = 'of the user'")
        console.snippet("result = 'of the snippet'")
        console.run("seen = result")

        assert console.user_ns["seen"] == "of the user"
        assert console.main["result"] == "of the snippet"

    def test_module_attributes_left_by_run_magic_are_not_carried(self, console):
        # %run copies the namespace of its temporary module into the console.
        console.main["__doc__"] = None
        console.run("__doc__ = 'Module created for script run in IPython'\n__nonzero__ = lambda: True\nmyParam = 3")

        assert console.main["__doc__"] is None
        assert "__nonzero__" not in console.main
        assert console.main["myParam"] == 3


class TestMainToConsole:
    def test_console_reads_what_a_snippet_assigned_since(self, console):
        console.run("a = 1")
        console.snippet("a = 2")
        console.run("seen = a")

        assert console.main["seen"] == 2

    def test_console_loses_a_name_a_snippet_deleted(self, console):
        console.run("a = 1")
        console.snippet("del a")

        with pytest.raises(NameError):
            console.run("a")

    def test_unrelated_cell_does_not_bring_the_old_value_back(self, console):
        console.run("a = 1")
        console.snippet("a = 2")
        console.run("b = 0")

        assert console.main["a"] == 2

    def test_value_set_in_main_while_a_cell_runs_is_kept(self, console):
        console.run("a = 1")
        console.sync.beforeCell()
        console.main["a"] = 7  # a snippet during a long cell, e.g. O.run(wait=True)
        console.user_ns["b"] = 0
        console.sync.afterCell()

        assert console.main["a"] == 7
        assert console.main["b"] == 0


class TestEdges:
    def test_cell_without_before_hook_is_skipped(self, console):
        # The bridge was started from the console: only the after hook fires for that cell.
        console.user_ns["a"] = 1
        console.sync.afterCell()

        assert "a" not in console.main

    def test_shell_that_works_in_main_is_left_alone(self):
        main = {"__name__": "__main__"}

        class Shell:
            user_ns = main
            user_ns_hidden = {}

        sync = NamespaceSync(Shell(), target=main)
        sync.beforeCell()
        main["a"] = 1
        sync.afterCell()

        assert main["a"] == 1

    def test_broken_shell_does_not_raise_into_the_console(self):
        sync = NamespaceSync(object(), target={})

        sync.beforeCell()
        sync.afterCell()

    def test_default_target_is_main(self):
        import __main__

        assert NamespaceSync(object())._target is __main__.__dict__
