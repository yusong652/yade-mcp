# yade-mcp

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

**yade-mcp** 通过 [Model Context Protocol](https://modelcontextprotocol.io/) 把 AI 智能体接到开源离散元引擎 [YADE](https://yade-dem.org/) 上。智能体可以查阅 YADE 的文档、在运行中的 YADE 会话里执行代码、把长仿真作为后台任务跑起来，还能读到你在 YADE 控制台敲了什么。

![yade-mcp 演示](https://raw.githubusercontent.com/yusong652/yade-mcp/assets/assets/demo.gif)

## 为什么用 yade-mcp

- **智能体与 YADE 进程分离**：YADE 不必成为智能体的子进程。它仍是一个交互式会话，控制台和 Qt 视图都在，同一个仿真可以跨会话、跨智能体使用。
- **控制台人机交互**：智能体看得到你在 YADE 控制台敲的内容，它的代码也在同一个会话里执行，双方同时在同一个仿真上工作。
- **任务运行时 REPL 依然可用**：任务运行中，智能体可以随时查看仿真状态和中间结果，无需停止任务。
- **长时仿真作为后台任务**：智能体提交脚本、跟踪输出，并可在迭代边界停下；仿真状态保留，可以调整后接着算。
- **可搜索、可浏览的文档**：YADE 的 Python API、手册和示例脚本，各是一棵可逐层浏览的树，一次关键词搜索覆盖三者，不启动 YADE 也能用；智能体在写代码前先查清 YADE 支持什么、各部件如何搭配，减少幻觉调用。
- **多客户端兼容**：支持 Claude Code、Codex CLI、Antigravity CLI、GitHub Copilot CLI、OpenCode、toyoura-nagisa 及其他 MCP 客户端。

## 工具 (7)

两个文档工具，不启动 YADE 也能用；五个执行工具需要 bridge，一个在 YADE 内运行的 Python 小包：

| 工具 | 用途 | Bridge |
| --- | --- | --- |
| `yade_browse_doc` | 按路径浏览一棵文档树（`source`：`python_api`，即 YADE Python 类树与模块；`manual`，即用户手册、DEM 公式推导与专题指南；或 `examples`，即 YADE `examples/` 目录下的脚本） | 否 |
| `yade_query_doc` | 跨文档的 BM25 关键词搜索 | 否 |
| `yade_execute_code` | 在运行中的 YADE 进程里同步执行 Python | 是 |
| `yade_execute_task` | 把脚本作为长时后台任务提交 | 是 |
| `yade_check_task_status` | 查看运行中或已结束任务的输出和状态 | 是 |
| `yade_interrupt_task` | 在迭代边界停下运行中的任务，或撤销排队中的任务 | 是 |
| `yade_list_tasks` | 列出已提交任务及其元数据 | 是 |

## 首次配置

### 前置条件

- 已安装 **[YADE](https://yade-dem.org/doc/installation.html)**
- 已安装 **[uv](https://docs.astral.sh/uv/getting-started/installation/)**。智能体客户端靠它提供的 `uvx` 启动 `yade-mcp`，没装的话客户端启动服务器时会报 `No such file or directory`。
- **一个 AI 智能体**：Claude Code、Codex CLI、Antigravity CLI，或任意支持 MCP 的客户端

### 智能体配置（推荐）

把下面这段复制给你的 AI 智能体，让它自己完成配置：

```text
Fetch and follow this bootstrap guide end-to-end:
https://raw.githubusercontent.com/yusong652/yade-mcp/master/docs/agentic/yade-mcp-bootstrap.md
```

### 手动配置

<details>
<summary>三步：注册 MCP 服务器、安装 bridge、启动 bridge</summary>

**1. 注册 MCP 服务器**（按你的客户端选一行）：

```bash
# Claude Code
claude mcp add yade-mcp -- uvx yade-mcp

# Codex CLI
codex mcp add yade-mcp -- uvx yade-mcp

# Antigravity CLI
agy mcp add yade-mcp uvx yade-mcp
```

或者手动填 MCP 配置文件：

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

**2. 把 bridge 装进 YADE 自己的 Python。**

YADE 内嵌的是一个固定的解释器（Debian / Ubuntu 软件包用的是系统 `python3`，源码编译用的是编译时链接的那个）。conda 或 venv 里的 Python 是另一个解释器，装在那里的包 YADE 看不到。最稳的办法是从 YADE 内部安装，那里的 `sys.executable` 就是正确的解释器。在 YADE 控制台里：

```python
import sys, subprocess
subprocess.check_call([sys.executable, "-m", "pip", "install", "--user", "yade-mcp-bridge"])
```

两种可能的报错：

- `No module named pip`：这个解释器没有 pip。用系统包管理器装上，例如 `sudo apt install python3-pip`。
- `externally-managed-environment`（Debian 12、Ubuntu 23.04 及之后）：pip 默认拒绝 `--user`。在上面命令的 `"--user"` 后面加一项 `"--break-system-packages"`。

装完退出并重启 YADE，新的包目录才会被加载。

bridge 已提交合入 YADE 本体（[yade-dev/trunk !1187](https://gitlab.com/yade-dev/trunk/-/merge_requests/1187)）。随 YADE 发布之后这一步就不需要了，直接 `from yade import mcpbridge` 启动。

**3. 启动 bridge**，在 YADE 控制台里：

```python
import yade_mcp_bridge
yade_mcp_bridge.start()
```

会打印一行：`YADE MCP Bridge on http://localhost:9002, log: <cwd>/.yade-mcp/bridge.log`。

</details>

### 验证

重启你的 AI 智能体，让它确认已连上 YADE。它会调用 `yade_execute_code`，返回里的 `ok: true` 表示整条链路通了。如果调用失败，见 bootstrap 指南的[排障章节](https://github.com/yusong652/yade-mcp/blob/master/docs/agentic/yade-mcp-bootstrap.md#troubleshooting)。

## 日常启动

首次配置完成后，每次新开 YADE 会话只需要把 bridge 再启动一次。在 YADE 控制台里：

```python
import yade_mcp_bridge
yade_mcp_bridge.start()
```

MCP 客户端的配置是持久的，不用重做。

## 配置

### 端口

bridge 默认监听 9002。要换端口，传给 `start()`：

```python
yade_mcp_bridge.start(port=9008)
```

MCP 服务器默认连 9002，所以要用对应的 URL 注册：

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

### 容器

YADE 在容器里运行时，让 bridge 绑定所有网卡，容器外才能访问：

```python
yade_mcp_bridge.start(host="0.0.0.0")
```

启动容器时记得发布端口（Docker 用 `-p 9002:9002`）。

## 贡献

参见 [CONTRIBUTING.md](https://github.com/yusong652/yade-mcp/blob/master/CONTRIBUTING.md) 了解开发环境配置和贡献指南。

## 引用

如果你在研究中使用了 yade-mcp，请引用介绍它的论文：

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

## 许可证

MIT，参见 [LICENSE](https://github.com/yusong652/yade-mcp/blob/master/LICENSE)。
