"""Validation models and utilities for YADE MCP tools."""

from enum import Enum
from pathlib import PurePosixPath, PureWindowsPath
from typing import Annotated

from pydantic import Field
from pydantic.functional_validators import AfterValidator

# Search limits
DEFAULT_SEARCH_LIMIT = 10
MAX_SEARCH_LIMIT = 20

# Task/output pagination
DEFAULT_OUTPUT_LINES = 64
MAX_OUTPUT_LINES = 200
DEFAULT_TASK_LIST_LIMIT = 32
MAX_TASK_LIST_LIMIT = 100

# Blocking parameters stay under the shortest MCP client request timeout
# seen in practice (OpenCode 30 s), so the bridge answers before the
# client drops the result.
HARNESS_TIMEOUT_FLOOR_S = 20

# Timeout constraints (seconds)
MIN_TIMEOUT_S = 1
MAX_TIMEOUT_S = HARNESS_TIMEOUT_FLOOR_S

# Wait constraints (seconds)
MIN_WAIT_SECONDS = 0
MAX_WAIT_SECONDS = HARNESS_TIMEOUT_FLOOR_S

# Description constraints
DESCRIPTION_MAX_LENGTH = 200


def normalize_input(value: str | None, lowercase: bool = False) -> str:
    """Normalize user input: collapse whitespace, optionally lowercase."""
    if value is None:
        return ""
    normalized = " ".join(value.split())
    return normalized.lower() if lowercase else normalized


def validate_non_empty_string(value: str) -> str:
    """Validate that a string is not empty after stripping whitespace."""
    stripped = value.strip()
    if not stripped:
        raise ValueError("Value cannot be empty or whitespace only")
    return stripped


def validate_script_path(value: str) -> str:
    """Validate entry script path."""
    stripped = validate_non_empty_string(value)
    if not (PurePosixPath(stripped).is_absolute() or PureWindowsPath(stripped).is_absolute()):
        raise ValueError("script_path must be an absolute path")
    return stripped


def validate_task_description(value: str) -> str:
    """Validate task description text."""
    stripped = validate_non_empty_string(value)
    if len(stripped) > DESCRIPTION_MAX_LENGTH:
        raise ValueError(f"description is too long (max {DESCRIPTION_MAX_LENGTH} chars)")
    return stripped


class DocSource(str, Enum):
    """Documentation trees served by yade_browse_doc / yade_query_doc."""

    PYTHON_API = "python_api"
    MANUAL = "manual"
    EXAMPLES = "examples"


# Documentation search query
DocQuery = Annotated[
    str,
    AfterValidator(validate_non_empty_string),
    Field(
        ...,
        min_length=1,
        description=(
            "Search keywords or a name. Examples: 'friction material', 'gravity engine', "
            "'triaxial stress', 'randomDensePack', 'hertz mindlin'. Case-insensitive."
        ),
    ),
]

# Search limit
SearchLimit = Annotated[
    int,
    Field(
        default=DEFAULT_SEARCH_LIMIT,
        ge=1,
        le=MAX_SEARCH_LIMIT,
        description=f"Maximum number of results (1-{MAX_SEARCH_LIMIT}).",
    ),
]

TaskId = Annotated[
    str,
    AfterValidator(validate_non_empty_string),
    Field(..., description="Task ID returned by yade_execute_task or listed by yade_list_tasks"),
]

ScriptPath = Annotated[
    str,
    AfterValidator(validate_script_path),
    Field(..., description="Absolute path to entry Python script for YADE"),
]

TaskDescription = Annotated[
    str,
    AfterValidator(validate_task_description),
    Field(..., min_length=1, max_length=DESCRIPTION_MAX_LENGTH, description="Brief task purpose"),
]

SkipNewestTasks = Annotated[
    int,
    Field(default=0, ge=0, description="Skip N most recent tasks before listing"),
]

TaskListLimit = Annotated[
    int,
    Field(default=DEFAULT_TASK_LIST_LIMIT, ge=1, le=MAX_TASK_LIST_LIMIT, description="Max tasks to return"),
]

SkipNewestLines = Annotated[
    int,
    Field(default=0, ge=0, description="Skip N newest output lines, to page back to older output"),
]

OutputLimit = Annotated[
    int,
    Field(
        default=DEFAULT_OUTPUT_LINES,
        ge=1,
        le=MAX_OUTPUT_LINES,
        description="Max output lines to return, taken from the newest end",
    ),
]

FilterText = Annotated[
    str | None,
    Field(
        default=None,
        description="Only keep output lines containing this text (case-sensitive); applied before paging",
    ),
]

WaitSeconds = Annotated[
    float,
    Field(
        default=1,
        ge=MIN_WAIT_SECONDS,
        le=MAX_WAIT_SECONDS,
        description=(
            f"A short pause before reporting, at most {MAX_WAIT_SECONDS} s; ends sooner if the task ends. 0 = no pause."
        ),
    ),
]

ConsoleCode = Annotated[
    str,
    AfterValidator(validate_non_empty_string),
    Field(..., min_length=1, description="Python code to execute in YADE process"),
]

ConsoleTimeoutSeconds = Annotated[
    int,
    Field(
        default=10,
        ge=MIN_TIMEOUT_S,
        le=MAX_TIMEOUT_S,
        description="Seconds before the bridge aborts the snippet; longer work belongs in yade_execute_task.",
    ),
]
