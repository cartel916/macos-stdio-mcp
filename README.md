# macos-stdio-mcp — Zero-Dependency macOS Model Context Protocol Server

[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)
[![Python 3.10+](https://img.shields.io/badge/Python-3.10%2B_(stdlib_only)-3776AB.svg)](pyproject.toml)
[![MCP Protocol](https://img.shields.io/badge/MCP-2024--11--05_%E2%86%92_2025--06--18-6E56CF.svg)](macos_stdio_mcp.py)

A single-file, **zero-dependency** Python 3 `stdio` **Model Context Protocol (MCP)** server providing fast, read-only macOS workspace inspection, Spotlight search, image dimension inspection, and arbitrary-precision arithmetic for **Claude Desktop**, **Claude Code**, **Cursor**, and other MCP clients.

---

## Features

- **Zero external packages (`pip` / `uv` optional):** runs directly on any stock macOS Python 3.10+ interpreter without virtual-environment cold-start overhead.
- **Read-only by design:** exposes safe inspection and calculation primitives without arbitrary shell execution or file mutation tools.
- **Tools provided:**
  - `mac_search` — native macOS Spotlight (`mdfind`) filename queries (with `find` fallback) and `ripgrep`/`grep` content search.
  - `mac_recent_files` — inspect newest files in `~/Downloads` or any directory by media category (`photos`, `videos`, `documents`), extracting image pixel dimensions via `/usr/bin/sips`.
  - `mac_list_dir` — `mtime`-sorted directory listings with human-readable sizes.
  - `mac_read_file` — bounded, line-numbered UTF-8 file reader.
  - `mac_calc` — safe AST-evaluated 80-digit `Decimal` scientific calculator (`+`, `-`, `*`, `/`, `^`, `sqrt`, `sin`, `cos`, `log`, `pi`, `e`) immune to float-rounding drift and code injection.
  - `mac_system_info` — read-only macOS hardware (`sysctl`), `vm_stat` virtual memory, `uptime`, and `df -h` summary.

---

## Quickstart

### Claude Code

```bash
claude mcp add macos-stdio -- python3 /path/to/macos_stdio_mcp.py
```

### Claude Desktop (`~/Library/Application Support/Claude/claude_desktop_config.json`)

```json
{
  "mcpServers": {
    "macos-stdio": {
      "command": "python3",
      "args": ["/path/to/macos_stdio_mcp.py"]
    }
  }
}
```

### Run Protocol Tests

```bash
python3 tests/test_mcp_server.py
```

## License

[MIT License](LICENSE).
