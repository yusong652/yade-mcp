# yade-mcp

<!-- mcp-name: io.github.yusong652/yade-mcp -->

<p align="center">
  <img src="https://raw.githubusercontent.com/yusong652/yade-mcp/assets/assets/header.gif" alt="yade-mcp header" width="720">
</p>

[English](https://github.com/yusong652/yade-mcp/blob/master/README.md) | [简体中文](https://github.com/yusong652/yade-mcp/blob/master/README.zh-CN.md)

[![PyPI](https://img.shields.io/pypi/v/yade-mcp)](https://pypi.org/project/yade-mcp/)
[![Downloads](https://static.pepy.tech/badge/yade-mcp)](https://pepy.tech/project/yade-mcp)
[![GitHub stars](https://img.shields.io/github/stars/yusong652/yade-mcp)](https://github.com/yusong652/yade-mcp/stargazers)
[![Glama](https://glama.ai/mcp/servers/yusong652/yade-mcp/badges/score.svg)](https://glama.ai/mcp/servers/yusong652/yade-mcp)
[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](https://github.com/yusong652/yade-mcp/blob/master/LICENSE)
[![Python 3.10+](https://img.shields.io/badge/python-3.10%2B-blue)](https://www.python.org/)

`O.engines += [LLM()]  # yet another engine.`

**yade-mcp** connects AI agents to [YADE](https://yade-dem.org/), the open-source discrete element method engine, through the [Model Context Protocol](https://modelcontextprotocol.io/). The agent looks things up in YADE's documentation, runs code in a live YADE session, launches long simulations as background tasks, and reads what you type at the YADE console.

![yade-mcp demo](https://raw.githubusercontent.com/yusong652/yade-mcp/assets/assets/demo.gif)

## Why yade-mcp

- **Agent and YADE in separate processes**: YADE does not have to be a subprocess of the agent. It stays an interactive session, with its console and Qt view, and the same simulation is reachable across sessions and across agents.
- **Human-agent interaction at the console**: the agent sees what you type at the YADE console and runs its code in the same session, so both work on the same simulation at the same time.
- **Live REPL alongside running tasks**: the agent reads the simulation state and intermediate results while a task runs, without stopping it.
- **Long simulations as background tasks**: the agent submits a script, follows its output, and can stop it at an iteration boundary; the simulation state is kept, so it can adjust and continue.
- **Searchable and browsable documentation**: the Python API, the manual and the example scripts of YADE, each a tree to walk, with one keyword search over all three, available without YADE running; the agent looks up what YADE supports and how its parts go together before writing code, reducing hallucinated calls.
- **Multi-client compatible**: works with Claude Code, Codex CLI, Antigravity CLI, GitHub Copilot CLI, OpenCode, toyoura-nagisa, and other MCP clients.

## Tools (7)

Two documentation tools, which work without YADE running, and five execution tools, which require the bridge, a small Python package that runs inside YADE:

| Tool | Purpose | Bridge |
| --- | --- | --- |
| `yade_browse_doc` | Walk a documentation tree by path (`source`: `python_api`, the YADE Python class tree and modules, `manual`, the user manual, DEM formulation and topic guides, or `examples`, the scripts of YADE's `examples/`) | No |
| `yade_query_doc` | BM25 keyword search across the documentation | No |
| `yade_execute_code` | Run Python in the live YADE process; returns synchronously | Yes |
| `yade_execute_task` | Submit a script as a long-running background task | Yes |
| `yade_check_task_status` | Inspect a running or finished task (output, status) | Yes |
| `yade_interrupt_task` | Stop a running task at an iteration boundary, or cancel a queued one | Yes |
| `yade_list_tasks` | List submitted tasks with metadata | Yes |

## First-time Setup

### Prerequisites

- **[YADE](https://yade-dem.org/doc/installation.html)** installed
- **[uv](https://docs.astral.sh/uv/getting-started/installation/)** installed. It provides the `uvx` launcher that agent clients use to run `yade-mcp`; without it the client reports `No such file or directory` when starting the server.
- **An AI agent**: Claude Code, Codex CLI, Antigravity CLI, or any MCP-capable client

### Agentic Setup (Recommended)

Copy this to your AI agent and let it self-configure:

```text
Fetch and follow this bootstrap guide end-to-end:
https://raw.githubusercontent.com/yusong652/yade-mcp/master/docs/agentic/yade-mcp-bootstrap.md
```

### Manual Setup

<details>
<summary>Three steps: register the MCP server, install the bridge, start it</summary>

**1. Register the MCP server** with your agent (use the line for yours):

```bash
# Claude Code
claude mcp add yade-mcp -- uvx yade-mcp

# Codex CLI
codex mcp add yade-mcp -- uvx yade-mcp

# Antigravity CLI
agy mcp add yade-mcp uvx yade-mcp
```

Or fill in the MCP config file by hand:

```json
{
  "mcpServers": {
    "yade-mcp": {
      "command": "uvx",
      "args": ["yade-mcp"]
    }
  }
}
```

**2. Install the bridge into YADE's Python.**

YADE embeds one specific interpreter (the system `python3` for the Debian and Ubuntu packages, or the one it was built against). A conda or venv Python is a different interpreter, and a package installed there is invisible to YADE. The reliable way to hit the right one is to install from inside YADE, where `sys.executable` is that interpreter. In the YADE console:

```python
import sys, subprocess
subprocess.check_call([sys.executable, "-m", "pip", "install", "--user", "yade-mcp-bridge"])
```

Two things can go wrong here:

- `No module named pip`: the interpreter has no pip. Install it with the system package manager, for example `sudo apt install python3-pip`.
- `externally-managed-environment` (Debian 12, Ubuntu 23.04 and later): pip refuses `--user` by default. Add `"--break-system-packages"` after `"--user"` in the command above.

Then exit and restart YADE so the new package directory is picked up.

The bridge is proposed for inclusion in YADE itself ([yade-dev/trunk !1187](https://gitlab.com/yade-dev/trunk/-/merge_requests/1187)). Once it ships with YADE, this step goes away and the bridge starts with `from yade import mcpbridge`.

**3. Start the bridge** in the YADE console:

```python
import yade_mcp_bridge
yade_mcp_bridge.start()
```

It prints one line: `YADE MCP Bridge on http://localhost:9002, log: <cwd>/.yade-mcp/bridge.log`.

</details>

### Verify

Restart your AI agent and ask it to check that it is connected to YADE. It calls `yade_execute_code`; `ok: true` in the response means the whole chain works. If the call fails, see [Troubleshooting](https://github.com/yusong652/yade-mcp/blob/master/docs/agentic/yade-mcp-bootstrap.md#troubleshooting) in the bootstrap guide.

## Daily Startup

Once first-time setup is done, each new YADE session only needs the bridge started again. In the YADE console:

```python
import yade_mcp_bridge
yade_mcp_bridge.start()
```

The MCP client config persists.

## Configuration

### Port

The bridge listens on 9002 by default. To use another port, pass it to `start()`:

```python
yade_mcp_bridge.start(port=9008)
```

The MCP server connects to 9002 unless told otherwise, so register it with the matching URL:

```json
{
  "mcpServers": {
    "yade-mcp": {
      "command": "uvx",
      "args": ["yade-mcp", "--bridge-url", "http://localhost:9008"]
    }
  }
}
```

### Container

When YADE runs inside a container, bind the bridge to all interfaces so it is reachable from outside:

```python
yade_mcp_bridge.start(host="0.0.0.0")
```

Publish the port when starting the container (for Docker, `-p 9002:9002`).

## Contributing

See [CONTRIBUTING.md](https://github.com/yusong652/yade-mcp/blob/master/CONTRIBUTING.md) for development setup and guidelines.

## Citation

If you use yade-mcp in your research, please cite the paper that describes it:

> Han, Y., Uzuoka, R., Ueda, K. (2026). Connecting AI Agents to Live Discrete Element Simulations via the Model Context Protocol. [arXiv:2611.33926](https://arxiv.org/abs/2611.33926).

```bibtex
@misc{han2026demmcp,
  title         = {Connecting {AI} Agents to Live Discrete Element Simulations via the {Model Context Protocol}},
  author        = {Han, Yusong and Uzuoka, Ryosuke and Ueda, Kyohei},
  year          = {2026},
  eprint        = {2611.33926},
  archivePrefix = {arXiv},
  primaryClass  = {cs.CE},
  url           = {https://arxiv.org/abs/2611.33926}
}
```

## License

MIT, see [LICENSE](https://github.com/yusong652/yade-mcp/blob/master/LICENSE).
