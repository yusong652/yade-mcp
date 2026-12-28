"""Tests for TaskRunner's AsyncAbort path — the async-exc escape
hatch that handles pure-Python deadloops that the flag/PyRunner path
cannot reach."""

import sys
import threading
import types
from unittest.mock import MagicMock

import pytest
from yade_mcp_bridge.execution.taskRunner import TaskRunner
from yade_mcp_bridge.runtime.signals import (
    _execThreadIds,
    clearInterrupt,
    getExecThread,
)


@pytest.fixture
def fake_yade(monkeypatch):
    module = types.ModuleType("yade")
    module.O = MagicMock()
    module.O.running = False
    module.O.subStep = -1
    module.O.subStepping = False
    monkeypatch.setitem(sys.modules, "yade", module)
    yield module.O


@pytest.fixture
def runner():
    taskManager = MagicMock()
    taskManager.tasks = {}
    # These tests call _execute directly; the queue is not involved.
    return TaskRunner(taskManager=taskManager, taskExecutor=MagicMock())


@pytest.fixture
def scratch(tmp_path):
    def make(content):
        scriptPath = tmp_path / "s.py"
        scriptPath.write_text(content, encoding="utf-8")
        from yade_mcp_bridge.utils import FileBuffer

        buffer = FileBuffer(str(tmp_path / "task.log"))
        return str(scriptPath), buffer

    return make


@pytest.fixture(autouse=True)
def _cleanup():
    _execThreadIds.clear()
    for tid in ("ti-1", "ti-2", "ti-3", "ti-reg"):
        clearInterrupt(tid)
    yield
    _execThreadIds.clear()
    for tid in ("ti-1", "ti-2", "ti-3", "ti-reg"):
        clearInterrupt(tid)


class TestAsyncAbort:
    def test_script_raising_taskinterrupt_returns_interrupted(self, fake_yade, runner, scratch):
        """User script directly raising AsyncAbort mirrors what the
        async-exc injection does from the outside."""
        code = "from yade_mcp_bridge.execution.termination import AsyncAbort\nraise AsyncAbort()\n"
        scriptPath, buffer = scratch(code)
        result = runner._execute(scriptPath, code, buffer, taskId="ti-1")

        assert result["status"] == "interrupted"
        assert "force-interrupted" in result["message"].lower()
        assert result["result"] is None

    def test_sim_is_paused_and_drained_on_taskinterrupt(self, fake_yade, runner, scratch):
        """If the task was mid-simulation when the async abort fires,
        _execute must ``O.pause()`` and wait for the step that is still
        computed, so the next task does not start in the middle of it."""
        fake_yade.running = True
        fake_yade.subStep = 0
        timer = threading.Timer(0.2, setattr, (fake_yade, "subStep", -1))
        timer.start()
        code = "from yade_mcp_bridge.execution.termination import AsyncAbort\nraise AsyncAbort()\n"
        scriptPath, buffer = scratch(code)
        result = runner._execute(scriptPath, code, buffer, taskId="ti-2")
        subStepAtReturn = fake_yade.subStep
        timer.join()

        assert result["status"] == "interrupted"
        fake_yade.pause.assert_called_once()
        assert subStepAtReturn == -1

    def test_sim_cleanup_skipped_when_not_running(self, fake_yade, runner, scratch):
        fake_yade.running = False
        code = "from yade_mcp_bridge.execution.termination import AsyncAbort\nraise AsyncAbort()\n"
        scriptPath, buffer = scratch(code)
        result = runner._execute(scriptPath, code, buffer, taskId="ti-3")

        assert result["status"] == "interrupted"
        fake_yade.pause.assert_not_called()

    def test_sim_cleanup_exception_is_swallowed(self, fake_yade, runner, scratch):
        """If O.pause itself raises during cleanup, the task must still
        report interrupted — never leak the cleanup exception as the
        task's top-line status."""
        fake_yade.running = True
        fake_yade.pause.side_effect = RuntimeError("sim zombie")
        code = "from yade_mcp_bridge.execution.termination import AsyncAbort\nraise AsyncAbort()\n"
        scriptPath, buffer = scratch(code)
        result = runner._execute(scriptPath, code, buffer, taskId="ti-4")

        assert result["status"] == "interrupted"


class TestRegistryLifecycle:
    def test_execute_registers_and_unregisters_thread(self, fake_yade, runner, scratch):
        """Script body must see its own tid in the registry (so the
        interrupt handler can find it), and the registry must be empty
        after the task returns."""
        code = (
            "import threading\n"
            "from yade_mcp_bridge.runtime.signals import getExecThread\n"
            "result = (getExecThread('ti-reg'), threading.get_ident())\n"
        )
        scriptPath, buffer = scratch(code)
        result = runner._execute(scriptPath, code, buffer, taskId="ti-reg")

        assert result["status"] == "success"
        # The script captured (registered_tid, actual_tid) — they must match.
        registered, actual = result["result"]
        assert registered is not None
        assert registered == actual
        # Post-return the registry must be clean.
        assert getExecThread("ti-reg") is None
