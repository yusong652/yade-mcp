"""Unified tool response envelope contracts with response size enforcement."""

from __future__ import annotations

import json
from typing import Any

from pydantic import BaseModel, Field, model_validator

# Serialized response cap: 2^17 chars ≈ 32k English tokens, a tokenizer-free
# proxy sized so the largest docs listing and max-pagination task output fit.
MAX_RESPONSE_CHARS = 131_072

# Stripped from a docs listing's entries in this order (most verbose first)
# when a response exceeds the cap; names are always preserved.
_STRIPPABLE_ENTRY_FIELDS = ("description", "signature")


class ToolError(BaseModel):
    """Structured business error for tool payloads."""

    code: str = Field(description="Stable machine-readable error code")
    message: str = Field(description="Human-readable error summary")
    details: dict[str, Any] | None = Field(default=None, description="Optional structured error details")


class ToolEnvelope(BaseModel):
    """Unified response shape for all tool business results."""

    ok: bool = Field(description="Business-level success flag")
    data: Any | None = Field(default=None, description="Tool-specific payload")
    error: ToolError | None = Field(default=None, description="Structured error payload")

    @model_validator(mode="after")
    def _validate_coherence(self) -> ToolEnvelope:
        if self.ok and self.error is not None:
            raise ValueError("ok=true responses must not include error")
        if not self.ok and self.error is None:
            raise ValueError("ok=false responses must include error")
        return self


def _truncate_strings_in_data(data: Any, budget: int) -> Any:
    """Recursively truncate long string values to fit within budget."""
    if isinstance(data, str):
        if len(data) > budget:
            cut = data[:budget].rsplit("\n", 1)[0]
            return cut + f"\n... (truncated, {len(data)} total chars. Use pagination or filter to see more.)"
        return data
    if isinstance(data, dict):
        return {k: _truncate_strings_in_data(v, budget) for k, v in data.items()}
    if isinstance(data, list):
        return [_truncate_strings_in_data(item, budget) for item in data]
    return data


def _entries_of(data: Any) -> list[dict[str, Any]] | None:
    """Return the ``entries`` list from a docs-shaped data dict, or None."""
    if not isinstance(data, dict):
        return None
    entries = data.get("entries")
    if isinstance(entries, list) and all(isinstance(e, dict) for e in entries):
        return entries
    return None


def _strip_entry_field(entries: list[dict[str, Any]], field: str) -> None:
    """Remove ``field`` from every entry in place (no-op if absent)."""
    for entry in entries:
        entry.pop(field, None)


def _enforce_size(envelope: dict[str, Any], max_chars: int = MAX_RESPONSE_CHARS) -> dict[str, Any]:
    """Shrink an over-cap envelope progressively, preserving as much signal as possible."""
    serialized = json.dumps(envelope, ensure_ascii=False)
    if len(serialized) <= max_chars:
        return envelope

    # Step 1: truncate long string fields (output, doc, description text).
    per_field_budget = max_chars // 2
    envelope["data"] = _truncate_strings_in_data(envelope.get("data"), per_field_budget)
    serialized = json.dumps(envelope, ensure_ascii=False)
    if len(serialized) <= max_chars:
        return envelope

    # Step 2: progressive field stripping on a docs listing's entries.
    entries = _entries_of(envelope.get("data"))
    if entries is not None:
        for field in _STRIPPABLE_ENTRY_FIELDS:
            _strip_entry_field(entries, field)
            envelope["data"]["hint"] = (
                f"The listing exceeded the {max_chars}-char response limit, so descriptions are left out. "
                "Browse an entry for its documentation."
            )
            serialized = json.dumps(envelope, ensure_ascii=False)
            if len(serialized) <= max_chars:
                return envelope

    # Step 3: last resort.
    envelope["data"] = {
        "_truncated": True,
        "_message": (
            f"Response exceeds cap ({len(serialized)} chars) even after trimming. Use a more specific query or path."
        ),
        "_original_size": len(serialized),
    }
    return envelope


def build_ok(data: Any) -> dict[str, Any]:
    """Build, validate, and size-enforce a success envelope."""
    envelope = ToolEnvelope(ok=True, data=data).model_dump(exclude_none=True)
    return _enforce_size(envelope)


def build_error(
    code: str,
    message: str,
    details: dict[str, Any] | None = None,
    *,
    data: Any | None = None,
) -> dict[str, Any]:
    """Build and validate an error envelope."""
    return ToolEnvelope(
        ok=False,
        data=data,
        error=ToolError(code=code, message=message, details=details),
    ).model_dump(exclude_none=True)
