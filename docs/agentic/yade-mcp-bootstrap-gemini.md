# yade-mcp Bootstrap (Gemini CLI)

> **Note:** Google has transitioned its terminal agent experience from Gemini CLI to **Antigravity CLI (`agy`)**. Going forward, Gemini CLI is no longer tuned for newer Gemini models (such as Gemini 4), so migrating to Antigravity CLI is recommended — see [`yade-mcp-bootstrap-antigravity.md`](yade-mcp-bootstrap-antigravity.md).

Use this profile only if you are still running Gemini CLI (for example, via enterprise Gemini Code Assist or an API key).

## Step 1 (Gemini CLI) - Configure MCP

[AGENT]

Default target: workspace-level `.gemini/settings.json`.
Use user-level Gemini config only if the user explicitly requests global sharing.

Add/merge this MCP entry:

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

If `uvx` is unavailable, fallback to:

```json
{
  "mcpServers": {
    "yade-mcp": {
      "command": "uv",
      "args": ["tool", "run", "yade-mcp"]
    }
  }
}
```

[USER ACTION REQUIRED]

Always close and reopen Gemini CLI session before continuing.

Then continue to Step 2 and verify with `yade_list_tasks` at the end of bootstrap.

## Continue with common bootstrap

After Step 1, continue from Step 2 in:

- `docs/agentic/yade-mcp-bootstrap.md`
