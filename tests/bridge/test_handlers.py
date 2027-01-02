"""Tests for bridge message handlers (tasks, interrupt)."""

from concurrent.futures import Future
from unittest.mock import MagicMock, patch

import pytest
from yade_mcp_bridge.execution.codeRunner import (
    _terminateStuckExecution,
    _timeoutResponse,
)
from yade_mcp_bridge.handlers.context import ServerContext
from yade_mcp_bridge.handlers.tasks import (
    handleCheckTaskStatus,
    handleExecuteTask,
    handleInterruptTask,
    handleListTasks,
)
from yade_mcp_bridge.runtime.signals import (
    _execThreadIds,
    _interruptRequested,
    clearCurrentTask,
    getCurrentTask,
    registerExecThread,
    setCurrentTask,
)


def _make_ctx(runtimeMode="console", tasks=None):
    """Create a ServerContext with mock dependencies."""
    taskManager = MagicMock()
    taskManager.tasks = tasks or {}
    taskRunner = MagicMock()
    codeRunner = MagicMock()
    codeExecutor = MagicMock()
    return ServerContext(
        taskManager=taskManager,
        taskRunner=taskRunner,
        codeRunner=codeRunner,
        codeExecutor=codeExecutor,
        runtimeMode=runtimeMode,
    )


# =========================================================================
# Check task status
# =========================================================================


class TestHandleCheckTaskStatus:
    def test_missing_task_id(self):
        ctx = _make_ctx()
        resp = handleCheckTaskStatus(ctx, {"request_id": "r1"})
        assert resp["ok"] is False
        assert resp["error"]["code"] == "missing_field"
        assert "task_id required" in resp["error"]["message"]

    def test_delegates_to_task_manager(self):
        ctx = _make_ctx()
        ctx.taskManager.getTaskStatus.return_value = {
            "ok": True,
            "data": {"status": "completed"},
        }
        resp = handleCheckTaskStatus(ctx, {"request_id": "r1", "task_id": "t1"})
        ctx.taskManager.getTaskStatus.assert_called_once_with(
            "t1",
            skipNewest=0,
            limit=64,
            filterText=None,
        )
        assert resp["ok"] is True
        assert resp["data"]["status"] == "completed"
        assert resp["request_id"] == "r1"

    def test_forwards_pagination_params(self):
        ctx = _make_ctx()
        ctx.taskManager.getTaskStatus.return_value = {"ok": True, "data": {"status": "running"}}
        handleCheckTaskStatus(
            ctx,
            {
                "request_id": "r1",
                "task_id": "t1",
                "skip_newest": 10,
                "limit": 32,
                "filter": "error",
            },
        )
        ctx.taskManager.getTaskStatus.assert_called_once_with(
            "t1",
            skipNewest=10,
            limit=32,
            filterText="error",
        )


# =========================================================================
# List tasks
# =========================================================================


class TestHandleListTasks:
    def test_delegates_to_task_manager(self):
        ctx = _make_ctx()
        ctx.taskManager.listAllTasks.return_value = {
            "ok": True,
            "data": [],
        }
        resp = handleListTasks(ctx, {"request_id": "r1"})
        ctx.taskManager.listAllTasks.assert_called_once_with(offset=0, limit=32)
        assert resp["ok"] is True

    def test_explicit_null_limit_uses_default(self):
        ctx = _make_ctx()
        ctx.taskManager.listAllTasks.return_value = {"ok": True, "data": []}
        handleListTasks(ctx, {"request_id": "r1", "limit": None})
        ctx.taskManager.listAllTasks.assert_called_once_with(offset=0, limit=32)

    def test_passes_pagination(self):
        ctx = _make_ctx()
        ctx.taskManager.listAllTasks.return_value = {"ok": True, "data": []}
        handleListTasks(ctx, {"request_id": "r1", "skip_newest": 5, "limit": 10})
        ctx.taskManager.listAllTasks.assert_called_once_with(offset=5, limit=10)


# =========================================================================
# Interrupt task
# =========================================================================


class TestHandleInterruptTask:
    def test_missing_task_id(self):
        ctx = _make_ctx()
        resp = handleInterruptTask(ctx, {"request_id": "r1"})
        assert resp["ok"] is False
        assert resp["error"]["code"] == "missing_field"
        assert "task_id required" in resp["error"]["message"]

    def test_task_not_found(self):
        ctx = _make_ctx(tasks={})
        resp = handleInterruptTask(ctx, {"request_id": "r1", "task_id": "nope"})
        assert resp["ok"] is False
        assert resp["error"]["code"] == "not_found"
        assert "not found" in resp["error"]["message"].lower()

    def test_task_already_completed(self):
        task = MagicMock()
        task.status = "completed"
        ctx = _make_ctx(tasks={"t1": task})
        resp = handleInterruptTask(ctx, {"request_id": "r1", "task_id": "t1"})
        assert resp["ok"] is False
        assert resp["error"]["code"] == "already_terminal"
        assert "terminal state" in resp["error"]["message"].lower()

    def test_interrupt_running_task(self):
        from yade_mcp_bridge.runtime.signals import clearInterrupt, isTaskInterruptRequested

        task = MagicMock()
        task.status = "running"
        ctx = _make_ctx(tasks={"t1": task})
        clearInterrupt("t1")
        resp = handleInterruptTask(ctx, {"request_id": "r1", "task_id": "t1"})
        try:
            assert resp["ok"] is True
            assert resp["data"]["interrupt_requested"] is True
            assert isTaskInterruptRequested("t1") is True
            # No thread registered for "t1" → async-exc path must skip,
            # flag-only method reported.
            assert resp["data"]["method"] == "flag_only"
        finally:
            clearInterrupt("t1")

    def test_interrupt_running_task_with_registered_thread_fires_async_exc(self):
        """When TaskRunner has registered a live script thread for
        the task, the handler atomically unregisters and injects
        AsyncAbort. The test stands up a real thread to validate
        the end-to-end SetAsyncExc injection."""
        import threading

        from yade_mcp_bridge.execution.termination import AsyncAbort
        from yade_mcp_bridge.runtime.signals import (
            clearInterrupt,
            getExecThread,
            registerExecThread,
            unregisterExecThread,
        )

        task = MagicMock()
        task.status = "running"
        ctx = _make_ctx(tasks={"t2": task})
        clearInterrupt("t2")
        unregisterExecThread("t2")

        got_exception: list[BaseException] = []
        started: list[bool] = []

        def _loop():
            started.append(True)
            try:
                while True:
                    pass  # pure-Python bytecode edge every instruction
            except BaseException as e:
                got_exception.append(e)

        t = threading.Thread(target=_loop, name="script-t2", daemon=True)
        t.start()
        # Busy-spin until the thread signals it's in the loop.
        for _ in range(100):
            if started:
                break
            import time as _time

            _time.sleep(0.01)
        registerExecThread("t2", t.ident)

        try:
            resp = handleInterruptTask(ctx, {"request_id": "r1", "task_id": "t2"})
            t.join(timeout=2.0)

            assert resp["ok"] is True
            assert resp["data"]["method"] == "flag_and_async_exc"
            assert not t.is_alive()
            assert len(got_exception) == 1
            assert isinstance(got_exception[0], AsyncAbort)
            # Atomicity check: registry must be cleared so a second
            # interrupt call can't re-inject during cleanup.
            assert getExecThread("t2") is None
        finally:
            t.join(timeout=1.0)
            clearInterrupt("t2")
            unregisterExecThread("t2")

    def test_interrupt_waits_for_the_flag_before_injecting(self):
        """A task inside O.run stops at the next PyRunner tick once the flag
        is set. The handler must give that a moment instead of injecting
        AsyncAbort at once, which would land in the runner's own handlers."""
        import threading
        import time as _time

        from yade_mcp_bridge.runtime.signals import (
            clearInterrupt,
            getExecThread,
            isTaskInterruptRequested,
            registerExecThread,
            unregisterExecThread,
        )

        task = MagicMock()
        task.status = "running"
        ctx = _make_ctx(tasks={"t4": task})
        clearInterrupt("t4")
        got_exception: list[BaseException] = []

        def _script():
            # Like the PyRunner tick: notice the flag, finish normally.
            try:
                while not isTaskInterruptRequested("t4"):
                    _time.sleep(0.005)
                _time.sleep(0.05)  # the runner's except/finally window
                unregisterExecThread("t4")
                task.status = "interrupted"
            except BaseException as e:
                got_exception.append(e)

        t = threading.Thread(target=_script, name="script-t4", daemon=True)
        t.start()
        registerExecThread("t4", t.ident)
        try:
            resp = handleInterruptTask(ctx, {"request_id": "r1", "task_id": "t4"})
            t.join(timeout=2.0)
            assert resp["ok"] is True
            assert resp["data"]["method"] == "flag_only"
            assert got_exception == []
            assert task.status == "interrupted"
            assert getExecThread("t4") is None
            assert isTaskInterruptRequested("t4") is False
        finally:
            t.join(timeout=1.0)
            clearInterrupt("t4")
            unregisterExecThread("t4")

    def test_second_interrupt_is_noop_on_async_exc_path(self):
        """Re-entrancy guard: once handler unregisters the thread on
        first interrupt, a second handler call must NOT re-inject
        (which would interrupt the script's except-block cleanup)."""
        from yade_mcp_bridge.runtime.signals import (
            clearInterrupt,
            unregisterExecThread,
        )

        task = MagicMock()
        task.status = "running"
        ctx = _make_ctx(tasks={"t3": task})
        clearInterrupt("t3")

        # Simulate: script thread already exited its body, registry cleared
        # by prior interrupt. A second call here should be flag-only.
        unregisterExecThread("t3")
        resp = handleInterruptTask(ctx, {"request_id": "r1", "task_id": "t3"})
        try:
            assert resp["ok"] is True
            assert resp["data"]["method"] == "flag_only"
        finally:
            clearInterrupt("t3")

    def test_interrupt_pending_task_cancels_it(self):
        """A task still waiting in the queue is canceled, not interrupted:
        its future is canceled and no interrupt flag is set."""
        from yade_mcp_bridge.runtime.signals import isTaskInterruptRequested

        future = Future()
        task = MagicMock()
        task.status = "pending"
        task.future = future
        ctx = _make_ctx(tasks={"t1": task})

        resp = handleInterruptTask(ctx, {"request_id": "r1", "task_id": "t1"})

        assert resp["ok"] is True
        assert resp["data"]["method"] == "canceled_while_queued"
        assert future.cancelled()
        assert not isTaskInterruptRequested("t1")

    def test_interrupt_pending_task_falls_back_when_already_started(self):
        """If the script starts between the status read and the cancel
        attempt, cancel() fails and the normal interrupt path takes over."""
        from yade_mcp_bridge.runtime.signals import clearInterrupt

        future = Future()
        future.set_running_or_notify_cancel()  # the worker beat us to it
        task = MagicMock()
        task.status = "pending"
        task.future = future
        ctx = _make_ctx(tasks={"t1": task})

        resp = handleInterruptTask(ctx, {"request_id": "r1", "task_id": "t1"})
        try:
            assert resp["ok"] is True
            assert resp["data"]["method"] in ("flag_only", "flag_and_async_exc")
        finally:
            clearInterrupt("t1")


# =========================================================================
# Execute task
# =========================================================================


class TestHandleExecuteTask:
    def test_missing_script_path(self):
        ctx = _make_ctx()
        resp = handleExecuteTask(ctx, {"request_id": "r1", "task_id": "t1"})
        assert resp["ok"] is False
        assert resp["error"]["code"] == "missing_field"
        assert "script_path required" in resp["error"]["message"]

    def test_delegates_to_script_runner(self):
        ctx = _make_ctx()
        ctx.taskRunner.run = MagicMock(return_value={"ok": True, "data": {"status": "pending"}})
        handleExecuteTask(
            ctx,
            {
                "request_id": "r1",
                "script_path": "/tmp/test.py",
                "description": "my task",
            },
        )
        ctx.taskRunner.run.assert_called_once_with("/tmp/test.py", "my task")

    def test_run_assigns_task_id(self, tmp_path, monkeypatch):
        """TaskRunner.run assigns the task_id and returns it in the data."""
        import os

        from yade_mcp_bridge.execution.taskRunner import TaskRunner
        from yade_mcp_bridge.paths import LOGS_DIR

        monkeypatch.chdir(tmp_path)
        os.makedirs(LOGS_DIR)
        script = tmp_path / "s.py"
        script.write_text("x = 1\n")
        taskManager = MagicMock()
        taskManager.tasks = {}

        result = TaskRunner(taskManager=taskManager, taskExecutor=MagicMock()).run(str(script), "desc")

        assert result["ok"] is True
        assert result["data"]["task_id"]

    def test_run_executes_through_queue(self, tmp_path, monkeypatch):
        """A submitted script runs via the TaskExecutor worker to completion."""
        import os

        from yade_mcp_bridge.execution import TaskExecutor
        from yade_mcp_bridge.execution.taskRunner import TaskRunner
        from yade_mcp_bridge.paths import LOGS_DIR
        from yade_mcp_bridge.tasks import TaskManager

        monkeypatch.chdir(tmp_path)
        os.makedirs(LOGS_DIR)
        script = tmp_path / "s.py"
        script.write_text("print(41 + 1)\n")
        taskManager = TaskManager()
        taskExecutor = TaskExecutor()
        taskExecutor.start()

        result = TaskRunner(taskManager, taskExecutor).run(str(script), "desc")

        taskId = result["data"]["task_id"]
        outcome = taskManager.tasks[taskId].future.result(timeout=5)
        assert outcome["status"] == "success"
        assert outcome["output"].strip() == "42"
        assert taskManager.tasks[taskId].status == "completed"

    def test_run_accepts_script_with_utf8_bom(self, tmp_path, monkeypatch):
        """Windows editors and PowerShell start a UTF-8 file with a BOM;
        python script.py accepts it, and so does a task."""
        import os

        from yade_mcp_bridge.execution import TaskExecutor
        from yade_mcp_bridge.execution.taskRunner import TaskRunner
        from yade_mcp_bridge.paths import LOGS_DIR
        from yade_mcp_bridge.tasks import TaskManager

        monkeypatch.chdir(tmp_path)
        os.makedirs(LOGS_DIR)
        script = tmp_path / "bom.py"
        script.write_bytes(b"\xef\xbb\xbf" + "print('caf\u00e9')\n".encode())
        taskManager = TaskManager()
        taskExecutor = TaskExecutor()
        taskExecutor.start()

        result = TaskRunner(taskManager, taskExecutor).run(str(script), "desc")

        taskId = result["data"]["task_id"]
        outcome = taskManager.tasks[taskId].future.result(timeout=5)
        assert outcome["status"] == "success"
        assert outcome["output"].strip() == "caf\u00e9"

    def test_run_reports_submit_time_and_no_start_time(self, tmp_path, monkeypatch):
        import os

        from yade_mcp_bridge.execution.taskRunner import TaskRunner
        from yade_mcp_bridge.paths import LOGS_DIR

        monkeypatch.chdir(tmp_path)
        os.makedirs(LOGS_DIR)
        script = tmp_path / "s.py"
        script.write_text("x = 1\n")
        taskManager = MagicMock()
        taskManager.tasks = {}

        data = TaskRunner(taskManager=taskManager, taskExecutor=MagicMock()).run(str(script), "desc")["data"]

        assert data["status"] == "pending"
        assert data["submit_time"] is not None
        assert data["start_time"] is None

    def test_cancel_queued_task_end_to_end(self, tmp_path, monkeypatch):
        """While the worker is busy, interrupting a queued task cancels it;
        the queued script never runs."""
        import os

        from yade_mcp_bridge.execution import TaskExecutor
        from yade_mcp_bridge.execution.taskRunner import TaskRunner
        from yade_mcp_bridge.paths import LOGS_DIR
        from yade_mcp_bridge.tasks import TaskManager

        monkeypatch.chdir(tmp_path)
        os.makedirs(LOGS_DIR)
        release = tmp_path / "release"
        blocker = tmp_path / "blocker.py"
        blocker.write_text(f"import os, time\nwhile not os.path.exists({str(release)!r}):\n    time.sleep(0.01)\n")
        marker = tmp_path / "marker"
        queued = tmp_path / "queued.py"
        queued.write_text(f"open({str(marker)!r}, 'w').close()\n")

        taskManager = TaskManager()
        taskExecutor = TaskExecutor()
        taskExecutor.start()
        runner = TaskRunner(taskManager, taskExecutor)

        blockerId = runner.run(str(blocker), "blocks the worker")["data"]["task_id"]
        queuedId = runner.run(str(queued), "waits in the queue")["data"]["task_id"]

        ctx = _make_ctx(tasks=taskManager.tasks)
        resp = handleInterruptTask(ctx, {"request_id": "r1", "task_id": queuedId})

        assert resp["ok"] is True
        assert resp["data"]["method"] == "canceled_while_queued"
        assert taskManager.tasks[queuedId].status == "canceled"

        # Unblock the worker; the canceled script must never have run.
        release.touch()
        taskManager.tasks[blockerId].future.result(timeout=5)
        assert not marker.exists()


# =========================================================================
# execute_code timeout termination
# =========================================================================


class TestTerminateStuckExecution:
    def setup_method(self):
        _execThreadIds.clear()
        _interruptRequested.clear()
        clearCurrentTask()

    def test_no_thread_registered_resolved_future(self):
        """Registry empty + future already done → 'finished' path, resolved."""
        future = Future()
        future.set_result({"status": "success", "output": "hi"})

        result = _terminateStuckExecution("req-1", future)

        assert result["result"] is not None
        assert result["method"] == "finished"
        assert result["result"]["status"] == "success"
        # requestInterrupt still fires, even on the finished path
        assert _interruptRequested.get("req-1") is True

    def test_no_thread_registered_running_future(self):
        """Registry empty + future running → 'unsettled'.
        Defensive: the ultra-narrow window where the registry is cleared but
        the CodeExecutor hasn't set the future's result yet."""
        future = Future()
        future.set_running_or_notify_cancel()
        result = _terminateStuckExecution("req-1", future)
        assert result["result"] is None
        assert result["method"] == "unsettled"

    def test_queued_future_is_cancelled(self):
        """Still in the queue → 'not_started': cancelled, and nothing else is touched."""
        future = Future()
        result = _terminateStuckExecution("req-1", future)
        assert result == {"method": "not_started", "result": None}
        assert future.cancelled()
        assert "req-1" not in _interruptRequested

    def test_async_exc_resolves_future_in_grace_period(self):
        """SetAsyncExc succeeds → future resolves → method=async_exc."""
        future = Future()

        registerExecThread("req-3", 77777)
        # Resolve future BEFORE calling — grace wait_for will see it immediately
        future.set_result({"status": "terminated", "output": "partial"})

        with patch(
            "yade_mcp_bridge.execution.codeRunner.injectAsyncException",
            return_value=1,
        ):
            result = _terminateStuckExecution("req-3", future)

        assert result["result"] is not None
        assert result["method"] == "async_exc"
        assert result["result"]["output"] == "partial"

    def test_stuck_in_c_when_future_never_resolves(self):
        """SetAsyncExc called but future never resolves → stuck_in_c."""
        future = Future()  # never resolved
        future.set_running_or_notify_cancel()

        registerExecThread("req-4", 88888)

        with (
            patch(
                "yade_mcp_bridge.execution.codeRunner.injectAsyncException",
                return_value=1,
            ),
            patch(
                "yade_mcp_bridge.execution.codeRunner._TERMINATION_GRACE_S",
                0.05,  # short grace to keep test fast
            ),
        ):
            result = _terminateStuckExecution("req-4", future)

        assert result["result"] is None
        assert result["method"] == "stuck_in_c"

    # --- cycle-interrupt path (standalone O.run inside execute_code) ---

    def test_cycle_interrupt_when_sim_running_and_no_task(self):
        """No task owns the sim + O.running → arm the flag, future
        resolves with status=interrupted → method='cycle_interrupt'."""
        future = Future()
        future.set_result({"status": "interrupted", "output": "paused"})

        # No task owns the sim (setup cleared _current_task_id).
        with patch(
            "yade_mcp_bridge.execution.codeRunner._simRunning",
            return_value=True,
        ):
            result = _terminateStuckExecution("cyc-1", future)

        assert result["result"] is not None
        assert result["method"] == "cycle_interrupt"
        assert result["result"]["output"] == "paused"
        # CAS-cleared on the way out; interrupt flag cleared too.
        assert getCurrentTask() is None
        assert _interruptRequested.get("cyc-1") is None

    def test_cycle_stuck_when_future_never_resolves(self):
        """Sim running, no task, but O.pause doesn't free O.run within
        grace → method='cycle_stuck', unresolved; state still cleaned."""
        future = Future()  # never resolved
        future.set_running_or_notify_cancel()

        with (
            patch(
                "yade_mcp_bridge.execution.codeRunner._simRunning",
                return_value=True,
            ),
            patch(
                "yade_mcp_bridge.execution.codeRunner._CYCLE_INTERRUPT_GRACE_S",
                0.05,  # short grace to keep test fast
            ),
        ):
            result = _terminateStuckExecution("cyc-2", future)

        assert result["result"] is None
        assert result["method"] == "cycle_stuck"
        assert getCurrentTask() is None
        assert _interruptRequested.get("cyc-2") is None

    def test_cycle_gate_skipped_when_task_owns_sim(self):
        """A task owns the sim (peek != None) → cycle gate skipped, the
        task's _current_task_id is never touched, async/self path runs."""
        future = Future()
        future.set_result({"status": "success", "output": "hi"})
        setCurrentTask("owner-task")

        with patch(
            "yade_mcp_bridge.execution.codeRunner._simRunning",
            return_value=True,
        ):
            result = _terminateStuckExecution("cyc-3", future)

        # Falls through to the non-cycle path; no exec thread registered
        # → 'finished'. The task's slot is untouched.
        assert result["method"] == "finished"
        assert getCurrentTask() == "owner-task"

    def test_cycle_gate_skipped_when_sim_not_running(self):
        """O not running (e.g. no YADE / pure-Python stuck) → cycle gate
        skipped, existing behavior preserved."""
        future = Future()
        future.set_result({"status": "terminated", "output": ""})

        # _simRunning defaults to False without YADE; assert explicitly.
        with patch(
            "yade_mcp_bridge.execution.codeRunner._simRunning",
            return_value=False,
        ):
            result = _terminateStuckExecution("cyc-4", future)

        assert result["method"] == "finished"
        assert result["result"] is not None


class TestTimeoutResponse:
    def test_resolved_returns_terminated(self):
        termination = {
            "method": "async_exc",
            "result": {"status": "terminated", "output": "hello"},
        }
        resp = _timeoutResponse("req-1", 3000, termination)
        assert resp["ok"] is False
        assert "status" not in resp
        assert resp["type"] == "execute_code_result"
        assert resp["request_id"] == "req-1"
        assert "aborted" in resp["error"]["message"].lower()
        assert resp["data"]["output"] == "hello"
        assert resp["error"]["code"] == "terminated"
        assert resp["error"]["details"]["method"] == "async_exc"

    def test_stuck_in_c_returns_timeout(self):
        termination = {
            "method": "stuck_in_c",
            "result": None,
        }
        resp = _timeoutResponse("req-3", 3000, termination)
        assert resp["ok"] is False
        assert resp["error"]["code"] == "timeout"
        assert "C extension" in resp["error"]["message"]
        assert resp["data"]["output"] == ""

    def test_cycle_interrupt_returns_interrupted(self):
        termination = {
            "method": "cycle_interrupt",
            "result": {"status": "interrupted", "output": "iter=500"},
        }
        resp = _timeoutResponse("req-5", 3000, termination)
        assert resp["ok"] is False
        assert resp["error"]["code"] == "interrupted"
        # Bridge states the fact (paused at a boundary); no client-tool names —
        # the agent pull-back to yade_execute_task lives in the MCP layer.
        assert "yade_" not in resp["error"]["message"]
        assert "paused" in resp["error"]["message"]
        assert resp["data"]["output"] == "iter=500"
        assert resp["error"]["details"]["method"] == "cycle_interrupt"

    def test_cycle_stuck_returns_timeout(self):
        termination = {
            "method": "cycle_stuck",
            "result": None,
        }
        resp = _timeoutResponse("req-6", 3000, termination)
        assert resp["ok"] is False
        assert resp["error"]["code"] == "timeout"
        assert "O.run" in resp["error"]["message"]
        assert resp["error"]["details"]["method"] == "cycle_stuck"

    def test_not_started_returns_timeout(self):
        resp = _timeoutResponse("req-8", 3000, {"method": "not_started", "result": None})
        assert resp["ok"] is False
        assert resp["error"]["code"] == "timeout"
        assert resp["error"]["details"]["method"] == "not_started"
        assert "not executed" in resp["error"]["message"]

    def test_unsettled_returns_timeout(self):
        # Defensive method: registry cleared but the future wasn't retrievable.
        termination = {
            "method": "unsettled",
            "result": None,
        }
        resp = _timeoutResponse("req-7", 3000, termination)
        assert resp["ok"] is False
        assert resp["error"]["code"] == "timeout"
        assert resp["error"]["details"]["method"] == "unsettled"

    def test_finished_returns_terminated(self):
        # The code raced the timeout and settled → terminated, with its stdout.
        termination = {
            "method": "finished",
            "result": {"status": "success", "output": "done"},
        }
        resp = _timeoutResponse("req-8", 3000, termination)
        assert resp["ok"] is False
        assert resp["error"]["code"] == "terminated"
        assert resp["data"]["output"] == "done"
        assert resp["error"]["details"]["method"] == "finished"


# =========================================================================
# execute_code hold limit
# =========================================================================


class TestExecuteHoldLimit:
    def test_execute_derives_hold_limit_from_timeout(self, monkeypatch):
        """_execute passes the request timeout plus the kill-chain graces as
        the hold limit, so the hold outlives the abort path and only expires
        for a snippet the abort could not reach."""
        import contextlib

        from yade_mcp_bridge.execution import codeRunner

        captured = {}

        @contextlib.contextmanager
        def fake_hold(maxHoldS=None):
            captured["max_hold_s"] = maxHoldS
            yield True

        monkeypatch.setattr(codeRunner, "holdSim", fake_hold)
        monkeypatch.setattr(codeRunner, "_simRunning", lambda: True)

        result = codeRunner._execute("req-hold", "1 + 1", timeoutMs=5000)

        assert result["status"] == "success"
        expected = 5.0 + codeRunner._CYCLE_INTERRUPT_GRACE_S + codeRunner._TERMINATION_GRACE_S + 1.0
        assert captured["max_hold_s"] == expected

    def test_execute_skips_hold_when_sim_idle(self, monkeypatch):
        """No task and no running sim → no hold at all."""
        from yade_mcp_bridge.execution import codeRunner

        called = {"hold": False}

        def fake_hold(**kwargs):
            called["hold"] = True

        monkeypatch.setattr(codeRunner, "holdSim", fake_hold)
        monkeypatch.setattr(codeRunner, "_simRunning", lambda: False)

        result = codeRunner._execute("req-nohold", "2 + 2", timeoutMs=5000)

        assert result["status"] == "success"
        assert called["hold"] is False


class TestExecuteWaitsForTheLastStep:
    """A snippet that calls O.pause() holds the cycle inside a step; that step
    is finished before the snippet returns."""

    def _run(self, monkeypatch, held, runningAfter):
        import contextlib

        from yade_mcp_bridge.execution import codeRunner

        events = []

        @contextlib.contextmanager
        def fake_hold(maxHoldS=None):
            yield held
            events.append("released")

        running = iter([True, runningAfter])
        monkeypatch.setattr(codeRunner, "holdSim", fake_hold)
        monkeypatch.setattr(codeRunner, "_simRunning", lambda: next(running))
        monkeypatch.setattr(codeRunner, "waitForStepEnd", lambda: events.append("waited"))

        assert codeRunner._execute("req-pause", "1 + 1", timeoutMs=5000)["status"] == "success"
        return events

    def test_waits_after_the_hold_when_the_snippet_stopped_the_run(self, monkeypatch):
        assert self._run(monkeypatch, held=True, runningAfter=False) == ["released", "waited"]

    def test_does_not_wait_while_the_run_goes_on(self, monkeypatch):
        assert self._run(monkeypatch, held=True, runningAfter=True) == ["released"]

    def test_does_not_wait_when_the_cycle_was_not_held(self, monkeypatch):
        assert self._run(monkeypatch, held=False, runningAfter=False) == ["released"]


class TestExecuteSystemExit:
    """sys.exit() in a snippet ends the snippet, not the thread that runs it."""

    @pytest.mark.parametrize("code", ["import sys; sys.exit()", "import sys; sys.exit(3)", "raise SystemExit"])
    def test_is_reported_as_an_error_of_the_snippet(self, monkeypatch, code):
        from yade_mcp_bridge.execution import codeRunner

        monkeypatch.setattr(codeRunner, "_simRunning", lambda: False)

        result = codeRunner._execute("req-exit", code, timeoutMs=5000)

        assert result["status"] == "error"
        assert result["exception_type"] == "SystemExit"

    def test_the_next_snippet_still_runs(self, monkeypatch):
        from yade_mcp_bridge.execution import codeRunner
        from yade_mcp_bridge.execution.codeExecutor import CodeExecutor

        monkeypatch.setattr(codeRunner, "_simRunning", lambda: False)
        executor = CodeExecutor()
        exited = executor.submit(codeRunner._execute, "req-exit", "import sys; sys.exit()", 5000)
        following = executor.submit(codeRunner._execute, "req-next", "print(1 + 1)", 5000)

        executor.runNext()
        executor.runNext()

        assert exited.result(timeout=1)["exception_type"] == "SystemExit"
        assert following.result(timeout=1)["output"] == "2\n"


@pytest.fixture
def mainNamespace():
    """``__main__`` as snippets and tasks see it; the names a test adds are removed again."""
    import __main__

    before = dict(__main__.__dict__)
    yield __main__.__dict__
    for name in set(__main__.__dict__) - set(before):
        del __main__.__dict__[name]
    __main__.__dict__.update(before)


def _runAsTask(tmp_path, content):
    from unittest.mock import MagicMock

    from yade_mcp_bridge.execution.taskRunner import TaskRunner
    from yade_mcp_bridge.utils import FileBuffer

    script = tmp_path / "s.py"
    script.write_text(content, encoding="utf-8")
    taskManager = MagicMock()
    taskManager.tasks = {}
    runner = TaskRunner(taskManager=taskManager, taskExecutor=MagicMock())
    return runner._execute(str(script), content, FileBuffer(str(tmp_path / "task.log")), taskId="t-1")


class TestResultIsTheUsersName:
    """A global called "result" is the user's: snippets and tasks neither remove nor read it."""

    def test_snippet_leaves_it_alone(self, monkeypatch, mainNamespace):
        from yade_mcp_bridge.execution import codeRunner

        monkeypatch.setattr(codeRunner, "_simRunning", lambda: False)
        mainNamespace["result"] = [0.1, 0.2]

        outcome = codeRunner._execute("req-iter", "print(len(result))", timeoutMs=5000)

        assert outcome["output"] == "2\n"
        assert mainNamespace["result"] == [0.1, 0.2]

    def test_snippet_that_assigns_it_returns_no_value(self, monkeypatch, mainNamespace):
        from yade_mcp_bridge.execution import codeRunner

        monkeypatch.setattr(codeRunner, "_simRunning", lambda: False)

        outcome = codeRunner._execute("req-assign", "result = 5", timeoutMs=5000)

        assert outcome == {"status": "success", "output": ""}
        assert mainNamespace["result"] == 5

    def test_task_leaves_it_alone(self, tmp_path, mainNamespace):
        mainNamespace["result"] = [0.1, 0.2]

        outcome = _runAsTask(tmp_path, "print('a script that only prints')\n")

        assert outcome["status"] == "success"
        assert mainNamespace["result"] == [0.1, 0.2]

    def test_task_that_assigns_it_returns_no_value(self, tmp_path, mainNamespace):
        outcome = _runAsTask(tmp_path, "result = 5\n")

        assert outcome["status"] == "success"
        assert "result" not in outcome
        assert mainNamespace["result"] == 5


class TestOnlyPrintedOutputComesBack:
    """The value of an expression is not returned: a snippet or a task gives back what it printed."""

    def test_snippet(self, monkeypatch, mainNamespace):
        from yade_mcp_bridge.execution import codeRunner

        monkeypatch.setattr(codeRunner, "_simRunning", lambda: False)

        assert codeRunner._execute("req-expr", "1 + 1", timeoutMs=5000) == {"status": "success", "output": ""}
        assert codeRunner._execute("req-print", "print(1 + 1)", timeoutMs=5000)["output"] == "2\n"

    def test_task(self, tmp_path, mainNamespace):
        outcome = _runAsTask(tmp_path, "1 + 1\n")

        assert outcome["status"] == "success"
        assert outcome["output"] == ""
        assert "result" not in outcome
        assert outcome["message"] == "Script executed: s.py"


class TestErrorKeepsTheOneBeforeIt:
    """An exception raised while another one is handled is reported with the first one in its traceback."""

    CODE = "try:\n    {}['missing']\nexcept KeyError:\n    raise ValueError('second')\n"

    def test_snippet(self, monkeypatch, mainNamespace):
        from yade_mcp_bridge.execution import codeRunner

        monkeypatch.setattr(codeRunner, "_simRunning", lambda: False)

        outcome = codeRunner._execute("req-chain", self.CODE, timeoutMs=5000)

        assert outcome["exception_type"] == "ValueError"
        assert "KeyError: 'missing'" in outcome["traceback"]

    def test_task(self, tmp_path, mainNamespace):
        outcome = _runAsTask(tmp_path, self.CODE)

        assert outcome["exception_type"] == "ValueError"
        assert "KeyError: 'missing'" in outcome["traceback"]


class TestCodeRunsOnce:
    """One expression that raises SyntaxError while it runs is not run again as statements."""

    CODE = "(ran.append(1), compile('(', 'broken', 'exec'))"

    def test_snippet(self, monkeypatch, mainNamespace):
        from yade_mcp_bridge.execution import codeRunner

        monkeypatch.setattr(codeRunner, "_simRunning", lambda: False)
        mainNamespace["ran"] = []

        outcome = codeRunner._execute("req-once", self.CODE, timeoutMs=5000)

        assert outcome["exception_type"] == "SyntaxError"
        assert mainNamespace["ran"] == [1]

    def test_task(self, tmp_path, mainNamespace):
        mainNamespace["ran"] = []

        outcome = _runAsTask(tmp_path, self.CODE + "\n")

        assert outcome["exception_type"] == "SyntaxError"
        assert mainNamespace["ran"] == [1]


class TestSnippetTimedOutInTheQueue:
    """A snippet whose time limit passes before it starts is taken out of the queue, not run later."""

    def test_is_not_run_later(self, monkeypatch, mainNamespace):
        from yade_mcp_bridge.execution import codeRunner
        from yade_mcp_bridge.execution.codeExecutor import CodeExecutor

        monkeypatch.setattr(codeRunner, "_simRunning", lambda: False)
        mainNamespace["ran"] = []
        executor = CodeExecutor()  # nothing takes from the queue: the thread that would is busy

        response = codeRunner.CodeRunner(executor).run("req-queued", "ran.append(1)", 50)

        assert response["error"]["code"] == "timeout"
        assert response["error"]["details"]["method"] == "not_started"
        assert executor.runNext() is True  # the entry is taken and skipped
        assert executor.runNext() is False
        assert mainNamespace["ran"] == []

    def test_waiting_behind_a_slow_snippet(self, monkeypatch, mainNamespace):
        import threading
        import time

        from yade_mcp_bridge.execution import codeRunner
        from yade_mcp_bridge.execution.codeExecutor import CodeExecutor

        monkeypatch.setattr(codeRunner, "_simRunning", lambda: False)
        mainNamespace["ran"] = []
        executor = CodeExecutor()
        stop = threading.Event()

        def pump():
            while not stop.is_set():
                executor.runNext()
                time.sleep(0.005)

        thread = threading.Thread(target=pump, daemon=True)
        thread.start()
        try:
            runner = codeRunner.CodeRunner(executor)
            slow = {}
            first = threading.Thread(
                target=lambda: slow.update(
                    runner.run("req-slow", "import time; time.sleep(0.4); ran.append('slow')", 5000)
                )
            )
            first.start()
            time.sleep(0.1)  # the slow snippet is running now
            queued = runner.run("req-queued", "ran.append('queued')", 100)
            first.join(timeout=5)
            following = runner.run("req-next", "print(ran)", 2000)
        finally:
            stop.set()
            thread.join(timeout=2)

        assert slow["ok"] is True
        assert queued["error"]["details"]["method"] == "not_started"
        assert following["data"]["output"] == "['slow']\n"


class TestNoAbortAfterSnippetError:
    """Once a snippet has ended with its own error, its time limit does not
    abort the thread: the AsyncAbort would be raised outside the snippet."""

    def test_thread_record_is_dropped_before_the_error_is_formatted(self, monkeypatch):
        from yade_mcp_bridge.execution import codeRunner
        from yade_mcp_bridge.runtime.signals import getExecThread

        monkeypatch.setattr(codeRunner, "_simRunning", lambda: False)
        recorded = []

        def formatError(exc, outputText, **kwargs):
            recorded.append(getExecThread("req-err"))
            return {"status": "error", "message": str(exc), "output": outputText}

        monkeypatch.setattr(codeRunner, "formatExecutionError", formatError)

        result = codeRunner._execute("req-err", "1 / 0", timeoutMs=5000)

        assert result["status"] == "error"
        assert recorded == [None]

    def test_time_limit_during_error_formatting_leaves_the_thread_alive(self, monkeypatch):
        import threading
        import time

        from yade_mcp_bridge.execution import codeRunner
        from yade_mcp_bridge.execution.codeExecutor import CodeExecutor

        monkeypatch.setattr(codeRunner, "_simRunning", lambda: False)

        def slowFormatError(exc, outputText, **kwargs):
            time.sleep(0.3)  # the 100 ms limit of the snippet passes here
            return {"status": "error", "message": str(exc), "output": outputText}

        monkeypatch.setattr(codeRunner, "formatExecutionError", slowFormatError)

        executor = CodeExecutor()
        stop = threading.Event()
        escaped = []

        def pump():
            try:
                while not stop.is_set():
                    executor.runNext()
                    time.sleep(0.005)
            except BaseException as exc:  # noqa: BLE001 — what would end the real pump thread
                escaped.append(exc)

        thread = threading.Thread(target=pump, daemon=True)
        thread.start()
        try:
            runner = codeRunner.CodeRunner(executor)
            runner.run("req-slow", "1 / 0", 100)
            following = runner.run("req-next", "print(1 + 1)", 2000)
        finally:
            stop.set()
            thread.join(timeout=2)

        assert escaped == []
        assert following["data"]["output"] == "2\n"
