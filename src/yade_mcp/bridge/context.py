"""Runtime context collection from the bridge and injection into tool responses.

The payload carries only the data; what the ``session`` and ``user_console``
fields mean is said once, in the server instructions (``server.py``).
"""

import functools
import logging
from collections.abc import Awaitable, Callable
from typing import Any

from yade_mcp.bridge.client import get_bridge_client
from yade_mcp.settings import is_debug_mode

logger = logging.getLogger("yade-mcp.context")

# Limits for one console entry. ``_context`` is attached after the response size
# limit in ``contracts.py``, so that limit does not cover it. The input limit is
# higher: most YADE example scripts fit, and code is hard to follow once cut.
MAX_CONSOLE_INPUT_CHARS = 8000
MAX_CONSOLE_OUTPUT_CHARS = 2000


async def fetch_bridge_context() -> dict[str, Any] | None:
    """Fetch runtime context from the bridge; None if unavailable or nothing new."""
    context: dict[str, Any] = {}

    try:
        client = await get_bridge_client()
        health = await client.unannounced_session()
        if health is not None:
            context["session"] = _format_session(health)
    except Exception as exc:
        logger.warning("Session context unavailable: %s", exc)

    try:
        client = await get_bridge_client()
        response = await client.consume_console_history()
        data = response.get("data") or {}
        entries = data.get("entries", [])
        if entries:
            context["user_console"] = {"entries": [_format_entry(e) for e in entries]}
    except Exception as exc:
        logger.warning("Console context unavailable: %s", exc)

    return context if context else None


def with_context(func: Callable[..., Awaitable[dict[str, Any]]]) -> Callable[..., Awaitable[dict[str, Any]]]:
    """Decorator that attaches bridge ``_context`` to a tool's envelope (success or error)."""

    @functools.wraps(func)
    async def wrapper(*args: Any, **kwargs: Any) -> dict[str, Any]:
        envelope = await func(*args, **kwargs)
        # Production mode: strip the diagnostic `error.details` tier before
        # the response leaves the MCP boundary.
        if not is_debug_mode() and isinstance(envelope, dict) and envelope.get("ok") is False:
            error = envelope.get("error")
            if isinstance(error, dict):
                error.pop("details", None)
        try:
            context = await fetch_bridge_context()
            if context and isinstance(envelope, dict):
                envelope["_context"] = context
        except Exception:
            logger.debug("Context injection skipped", exc_info=True)
        return envelope

    return wrapper


def _format_session(health: dict[str, Any]) -> dict[str, Any]:
    """Pick the facts an agent should know about the YADE process before working in it."""
    session = health.get("session") or {}
    formatted: dict[str, Any] = {}
    for key in ("yade_version", "threads", "logical_cpus"):
        if session.get(key) is not None:
            formatted[key] = session[key]
    if health.get("runtime_mode"):
        formatted["mode"] = health["runtime_mode"]
    if session.get("cwd"):
        formatted["cwd"] = session["cwd"]
    return formatted


def _format_entry(entry: dict[str, Any]) -> dict[str, Any]:
    """Format a console entry for LLM consumption.

    The bridge also sends ``result``, the value of an expression; it is left out
    because IPython prints that value, so ``output`` already has it.
    """
    formatted: dict[str, Any] = {"input": _clip(entry.get("input", ""), MAX_CONSOLE_INPUT_CHARS)}
    output = entry.get("output", "")
    if output:
        formatted["output"] = _clip(output, MAX_CONSOLE_OUTPUT_CHARS)
    if not entry.get("success", True):
        formatted["error"] = True
    return formatted


def _clip(text: str, max_chars: int) -> str:
    """Cut ``text`` to its head and tail when it is longer than ``max_chars``."""
    if len(text) <= max_chars:
        return text
    half = max_chars // 2
    return f"{text[:half]}\n... [{len(text) - 2 * half} chars omitted] ...\n{text[-half:]}"
