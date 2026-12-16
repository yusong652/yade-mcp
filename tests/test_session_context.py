"""The YADE session is described to the agent once per YADE process."""

from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from yade_mcp.bridge import context as ctx_module
from yade_mcp.bridge.client import YADEBridgeClient


def _health(session_id="a1", **session):
    body = {
        "ok": True,
        "version": "0.11.0",
        "runtime_mode": "console",
        "session": {
            "id": session_id,
            "yade_version": "20261209",
            "threads": 1,
            "logical_cpus": 24,
            "cwd": "/home/u/proj",
            **session,
        },
    }
    response = MagicMock()
    response.json.return_value = body
    return response


def _client_answering(*responses):
    client = YADEBridgeClient(url="http://bridge", sse_retry_interval_s=0.1, request_timeout_s=5.0)
    client._client = MagicMock()
    client._client.get = AsyncMock(side_effect=list(responses))
    return client


class TestUnannouncedSession:
    async def test_first_call_returns_the_session_and_later_calls_do_not_ask_again(self):
        client = _client_answering(_health())

        first = await client.unannounced_session()
        second = await client.unannounced_session()

        assert first["session"]["threads"] == 1
        assert second is None
        assert client._client.get.await_count == 1

    async def test_same_yade_after_a_reconnect_is_not_reported_twice(self):
        client = _client_answering(_health("a1"), _health("a1"))
        await client.unannounced_session()

        client._session_check_due = True  # what a new SSE stream sets

        assert await client.unannounced_session() is None
        assert client._client.get.await_count == 2

    async def test_restarted_yade_is_reported_again(self):
        client = _client_answering(_health("a1"), _health("b2", threads=24))
        await client.unannounced_session()

        client._session_check_due = True

        restarted = await client.unannounced_session()
        assert restarted["session"]["threads"] == 24

    async def test_failed_probe_is_retried_on_the_next_call(self):
        client = _client_answering(ConnectionError("bridge down"), _health())

        try:
            await client.unannounced_session()
        except ConnectionError:
            pass

        assert (await client.unannounced_session())["session"]["id"] == "a1"

    async def test_bridge_without_session_info_reports_its_mode_once(self):
        old = MagicMock()
        old.json.return_value = {"ok": True, "version": "0.10.2", "runtime_mode": "gui"}
        client = _client_answering(old)

        assert ctx_module._format_session(await client.unannounced_session()) == {"mode": "gui"}
        assert await client.unannounced_session() is None


class TestSessionInContext:
    def test_format_keeps_the_four_facts_and_drops_bridge_internals(self):
        formatted = ctx_module._format_session(_health().json())

        assert formatted == {
            "yade_version": "20261209",
            "threads": 1,
            "logical_cpus": 24,
            "mode": "console",
            "cwd": "/home/u/proj",
        }

    async def test_session_arrives_with_the_first_tool_response_only(self):
        client = _client_answering(_health())
        client.consume_console_history = AsyncMock(return_value={"data": {"entries": []}})

        with patch.object(ctx_module, "get_bridge_client", AsyncMock(return_value=client)):
            first = await ctx_module.fetch_bridge_context()
            second = await ctx_module.fetch_bridge_context()

        assert first["session"]["cwd"] == "/home/u/proj"
        assert second is None

    async def test_console_history_still_arrives_when_the_session_probe_fails(self):
        client = _client_answering(ConnectionError("no /health"))
        client.consume_console_history = AsyncMock(return_value={"data": {"entries": [{"input": "O.iter"}]}})

        with patch.object(ctx_module, "get_bridge_client", AsyncMock(return_value=client)):
            context = await ctx_module.fetch_bridge_context()

        assert "session" not in context
        assert context["user_console"] == {"entries": [{"input": "O.iter"}]}


class TestConsoleEntry:
    def test_result_is_not_repeated_after_the_output(self):
        entry = {"id": 1, "input": "1 + 1", "output": "2\n", "result": 2, "success": True}

        assert ctx_module._format_entry(entry) == {"input": "1 + 1", "output": "2\n"}

    @pytest.mark.parametrize(
        ("field", "limit"),
        [("input", ctx_module.MAX_CONSOLE_INPUT_CHARS), ("output", ctx_module.MAX_CONSOLE_OUTPUT_CHARS)],
    )
    def test_long_text_keeps_its_head_and_tail(self, field, limit):
        fits = "x" * limit
        long = "a" * limit + "b" * limit

        assert ctx_module._format_entry({field: fits})[field] == fits
        clipped = ctx_module._format_entry({field: long})[field]
        assert clipped == "a" * (limit // 2) + f"\n... [{limit} chars omitted] ...\n" + "b" * (limit // 2)
