#!/usr/bin/env python3
"""
macos-stdio-mcp — Lightweight Zero-Dependency Model Context Protocol (MCP) Server for macOS.

Implements JSON-RPC 2.0 over stdio (compatible with MCP protocol revisions 2024-11-05 through 2025-06-18).
Designed for Claude Desktop, Claude Code, Cursor, and MCP-compatible clients using only the Python 3
standard library:
  - mac_recent_files : inspect recent files by category (photos, videos, documents) with sips image dimensions
  - mac_list_dir     : mtime-sorted directory listing with human-readable sizes
  - mac_read_file    : line-numbered, bounded UTF-8 file reader
  - mac_search       : Spotlight (mdfind) filename lookup and ripgrep/grep content search
  - mac_calc         : safe AST arbitrary-precision (80-digit Decimal) scientific calculator
  - mac_system_info  : read-only macOS hardware, memory (vm_stat), uptime, and disk capacity summary
"""

from __future__ import annotations

import ast
import datetime
from decimal import Decimal, getcontext
import json
import math
import operator
import os
import platform
import re
import subprocess
import sys
from pathlib import Path

getcontext().prec = 80
HOME = str(Path.home())

TOOLS = [
    {
        "name": "mac_recent_files",
        "description": (
            "List the most recently modified files in a macOS directory (defaults to ~/Downloads). "
            "Supports filtering by category ('all', 'photos', 'videos', 'documents') and extracts "
            "pixel dimensions for images via /usr/bin/sips."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "directory": {
                    "type": "string",
                    "description": "Target directory (default: ~/Downloads)",
                    "default": "~/Downloads",
                },
                "category": {
                    "type": "string",
                    "enum": ["all", "photos", "videos", "documents"],
                    "default": "all",
                },
                "limit": {
                    "type": "integer",
                    "description": "Maximum number of entries to return (1-100, default: 10)",
                    "default": 10,
                },
            },
        },
    },
    {
        "name": "mac_list_dir",
        "description": "List directory contents on macOS sorted from most recent to oldest.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "path": {"type": "string", "description": "Directory path (e.g. ~, ~/Desktop, ~/Projects)"},
                "limit": {"type": "integer", "default": 50},
            },
            "required": ["path"],
        },
    },
    {
        "name": "mac_read_file",
        "description": "Read a bounded line range from a local UTF-8 text file with line numbers.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "path": {"type": "string", "description": "File path to read"},
                "start_line": {"type": "integer", "default": 1},
                "max_lines": {"type": "integer", "default": 200},
            },
            "required": ["path"],
        },
    },
    {
        "name": "mac_search",
        "description": "Fast macOS file search by filename (Spotlight mdfind + find fallback) or text content (ripgrep/grep).",
        "inputSchema": {
            "type": "object",
            "properties": {
                "query": {"type": "string", "description": "Filename substring or text pattern"},
                "directory": {"type": "string", "default": "~"},
                "mode": {"type": "string", "enum": ["filename", "content"], "default": "filename"},
                "limit": {"type": "integer", "default": 30},
            },
            "required": ["query"],
        },
    },
    {
        "name": "mac_calc",
        "description": (
            "Safe AST arbitrary-precision (80-digit Decimal) scientific calculator supporting large integers, "
            "decimals, powers, and standard math functions (sqrt, sin, cos, log, exp)."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "expression": {
                    "type": "string",
                    "description": "Mathematical expression to evaluate (e.g. '34567543245 * 243532 / 4 + sqrt(2)')",
                }
            },
            "required": ["expression"],
        },
    },
    {
        "name": "mac_system_info",
        "description": "Return read-only macOS hardware, Apple Silicon/CPU, memory (vm_stat), uptime, and disk usage diagnostics.",
        "inputSchema": {"type": "object", "properties": {}},
    },
]

CATEGORY_EXTS = {
    "photos": {".jpg", ".jpeg", ".png", ".heic", ".webp", ".gif", ".tiff", ".bmp", ".svg", ".avif"},
    "videos": {".mp4", ".mov", ".mkv", ".webm", ".avi", ".m4v"},
    "documents": {".pdf", ".doc", ".docx", ".xls", ".xlsx", ".csv", ".txt", ".md", ".json", ".zip"},
}


def _human_size(num: float) -> str:
    for unit in ("B", "KiB", "MiB", "GiB", "TiB"):
        if abs(num) < 1024.0:
            return f"{num:.1f} {unit}"
        num /= 1024.0
    return f"{num:.1f} PiB"


def _expand(p: str) -> Path:
    return Path(os.path.expanduser(p or "~")).resolve()


def _image_dims(path: Path) -> str:
    if not os.path.exists("/usr/bin/sips"):
        return ""
    try:
        out = subprocess.check_output(
            ["/usr/bin/sips", "-g", "pixelWidth", "-g", "pixelHeight", str(path)],
            stderr=subprocess.DEVNULL,
            timeout=2,
            text=True,
        )
        w = h = None
        for line in out.splitlines():
            if "pixelWidth:" in line:
                w = line.split(":")[-1].strip()
            elif "pixelHeight:" in line:
                h = line.split(":")[-1].strip()
        if w and h:
            return f" ({w}x{h}px)"
    except Exception:
        pass
    return ""


_SAFE_OPS = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: operator.truediv,
    ast.FloorDiv: operator.floordiv,
    ast.Mod: operator.mod,
    ast.Pow: operator.pow,
    ast.USub: operator.neg,
    ast.UAdd: operator.pos,
}

_SAFE_CONSTS = {
    "pi": Decimal(str(math.pi)),
    "e": Decimal(str(math.e)),
    "tau": Decimal(str(math.tau)),
}


def _eval_decimal(node: ast.AST) -> Decimal:
    if isinstance(node, ast.Expression):
        return _eval_decimal(node.body)
    if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)):
        return Decimal(str(node.value))
    if isinstance(node, ast.Name) and node.id in _SAFE_CONSTS:
        return _SAFE_CONSTS[node.id]
    if isinstance(node, ast.BinOp) and type(node.op) in _SAFE_OPS:
        if isinstance(node.op, ast.Pow):
            exp_val = _eval_decimal(node.right)
            if abs(exp_val) > Decimal("10000"):
                raise ValueError("Exponent magnitude exceeds safety limit (10000)")
        return _SAFE_OPS[type(node.op)](_eval_decimal(node.left), _eval_decimal(node.right))
    if isinstance(node, ast.UnaryOp) and type(node.op) in _SAFE_OPS:
        return _SAFE_OPS[type(node.op)](_eval_decimal(node.operand))
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
        fname = node.func.id
        if fname.startswith("_"):
            raise ValueError(f"Unsupported function: {fname}")
        fn = getattr(math, fname, None)
        if callable(fn):
            vals = [float(_eval_decimal(a)) for a in node.args]
            return Decimal(str(fn(*vals)))
    raise ValueError(f"Unsupported AST expression node: {type(node).__name__}")


def call_tool(name: str, args: dict) -> str:
    if name == "mac_calc":
        raw = str(args["expression"]).strip()
        norm = raw.replace("×", "*").replace("÷", "/").replace("^", "**")
        norm = re.sub(r"(?<=\d)\s*[xX]\s*(?=\d)", "*", norm)
        val = _eval_decimal(ast.parse(norm, mode="eval"))
        normalized = val.normalize()
        plain = f"{normalized:f}"
        int_part, dot, frac_part = plain.partition(".")
        sign = "-" if int_part.startswith("-") else ""
        digits = int_part.lstrip("-")
        grouped = f"{int(digits):,}" if digits else "0"
        formatted = f"{sign}{grouped}{dot}{frac_part}"
        return f"Expression: {raw}\nNormalized: {norm}\nExact: {plain}\nFormatted: {formatted}"

    if name == "mac_recent_files":
        target = _expand(args.get("directory", "~/Downloads"))
        cat = args.get("category", "all")
        limit = max(1, min(int(args.get("limit", 10)), 100))
        if not target.exists():
            return f"Directory not found: {target}"
        allowed = CATEGORY_EXTS.get(cat)
        entries = []
        for item in target.iterdir():
            if item.name.startswith("."):
                continue
            if allowed and item.suffix.lower() not in allowed:
                continue
            try:
                st = item.stat()
                entries.append((st.st_mtime, st.st_size, item))
            except OSError:
                continue
        entries.sort(key=lambda x: x[0], reverse=True)
        if not entries:
            return f"No matching files ({cat}) in {target}"
        lines = [f"Directory: {target} (newest first)"]
        for idx, (mtime, size, item) in enumerate(entries[:limit], 1):
            dt = datetime.datetime.fromtimestamp(mtime).strftime("%Y-%m-%d %H:%M:%S")
            dims = _image_dims(item) if item.suffix.lower() in CATEGORY_EXTS["photos"] else ""
            kind = "DIR" if item.is_dir() else "FILE"
            lines.append(f"{idx}. [{dt}] {item.name} — {_human_size(size)}{dims} ({kind})")
        return "\n".join(lines)

    if name == "mac_list_dir":
        target = _expand(args["path"])
        limit = max(1, min(int(args.get("limit", 50)), 200))
        if not target.exists():
            return f"Path not found: {target}"
        if target.is_file():
            st = target.stat()
            return f"File: {target} ({_human_size(st.st_size)})"
        items = []
        for x in target.iterdir():
            try:
                st = x.stat()
                items.append((st.st_mtime, st.st_size, x.is_dir(), x.name))
            except OSError:
                continue
        items.sort(key=lambda r: r[0], reverse=True)
        lines = [f"Contents of {target} ({len(items)} items, showing up to {limit}):"]
        for mtime, size, is_dir, fname in items[:limit]:
            dt = datetime.datetime.fromtimestamp(mtime).strftime("%Y-%m-%d %H:%M")
            tag = "[DIR]" if is_dir else _human_size(size)
            lines.append(f"- {dt} | {tag:>10} | {fname}")
        return "\n".join(lines)

    if name == "mac_read_file":
        target = _expand(args["path"])
        start = max(1, int(args.get("start_line", 1)))
        max_lines = max(1, min(int(args.get("max_lines", 200)), 800))
        if not target.is_file():
            return f"File not found: {target}"
        with open(target, "r", encoding="utf-8", errors="replace") as f:
            all_lines = f.readlines()
        chunk = all_lines[start - 1 : start - 1 + max_lines]
        numbered = "".join(f"{start + i}: {line}" for i, line in enumerate(chunk))
        end_line = start + len(chunk) - 1 if chunk else start
        return f"File: {target} (lines {start}..{end_line} of {len(all_lines)})\n{numbered}"

    if name == "mac_search":
        q = str(args["query"]).strip()
        if not q:
            raise ValueError("query must not be empty")
        root = str(_expand(args.get("directory", "~")))
        mode = args.get("mode", "filename")
        limit = max(1, min(int(args.get("limit", 30)), 100))
        if mode == "filename":
            safe_q = q.replace("'", "").replace('"', "")
            out: list[str] = []
            if os.path.exists("/usr/bin/mdfind"):
                proc = subprocess.run(
                    ["/usr/bin/mdfind", "-onlyin", root, f"kMDItemFSName == '*{safe_q}*'cd"],
                    capture_output=True,
                    text=True,
                    timeout=8,
                )
                out = [ln for ln in proc.stdout.strip().splitlines() if ln]
            if not out:
                proc = subprocess.run(
                    ["find", root, "-maxdepth", "4", "-iname", f"*{safe_q}*"],
                    capture_output=True,
                    text=True,
                    timeout=8,
                )
                out = [ln for ln in proc.stdout.strip().splitlines() if ln]
            return "\n".join(out[:limit]) if out else f"No filename matching '{q}' in {root}"
        rg = "/opt/homebrew/bin/rg" if os.path.exists("/opt/homebrew/bin/rg") else None
        if rg:
            cmd = [
                rg,
                "-rnI",
                "--max-count",
                "3",
                "--glob",
                "!node_modules/**",
                "--glob",
                "!.git/**",
                "--glob",
                "!Library/**",
                "--",
                q,
                root,
            ]
        else:
            cmd = [
                "grep",
                "-rnI",
                "--exclude-dir=node_modules",
                "--exclude-dir=.git",
                "--exclude-dir=Library",
                "--",
                q,
                root,
            ]
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=10)
        out = [ln for ln in proc.stdout.strip().splitlines() if ln]
        return "\n".join(out[:limit]) if out else f"No occurrence of '{q}' in {root}"

    if name == "mac_system_info":
        uname = f"{platform.system()} {platform.release()} ({platform.machine()})"
        cpu_brand = ""
        if sys.platform == "darwin":
            try:
                cpu_brand = subprocess.check_output(
                    ["/usr/sbin/sysctl", "-n", "machdep.cpu.brand_string"],
                    text=True,
                    timeout=2,
                ).strip()
            except Exception:
                pass
        df_out = subprocess.run(["df", "-h", HOME], capture_output=True, text=True, timeout=4).stdout.strip()
        uptime_out = subprocess.run(["uptime"], capture_output=True, text=True, timeout=4).stdout.strip()
        vm_out = ""
        if os.path.exists("/usr/bin/vm_stat"):
            vm_out = "\n".join(
                subprocess.run(["/usr/bin/vm_stat"], capture_output=True, text=True, timeout=4)
                .stdout.strip()
                .splitlines()[:10]
            )
        parts = [
            f"Platform: {uname}",
            f"Processor: {cpu_brand or platform.processor() or 'unknown'}",
            f"Uptime: {uptime_out}",
            "\n=== Disk Capacity ===",
            df_out,
        ]
        if vm_out:
            parts.extend(["\n=== Virtual Memory (vm_stat) ===", vm_out])
        return "\n".join(parts)

    raise ValueError(f"Unknown tool: {name}")


def send_msg(obj: dict) -> None:
    sys.stdout.write(json.dumps(obj, ensure_ascii=False) + "\n")
    sys.stdout.flush()


def main() -> None:
    for raw_line in sys.stdin:
        line = raw_line.strip()
        if not line or not line.startswith("{"):
            continue
        try:
            msg = json.loads(line)
        except json.JSONDecodeError:
            continue

        method = msg.get("method")
        req_id = msg.get("id")

        if method == "initialize":
            client_proto = (msg.get("params") or {}).get("protocolVersion") or "2024-11-05"
            send_msg(
                {
                    "jsonrpc": "2.0",
                    "id": req_id,
                    "result": {
                        "protocolVersion": client_proto,
                        "capabilities": {"tools": {}},
                        "serverInfo": {"name": "macos-stdio-mcp", "version": "0.2.0"},
                    },
                }
            )
        elif method in ("notifications/initialized", "notifications/cancelled"):
            continue
        elif method == "ping":
            if req_id is not None:
                send_msg({"jsonrpc": "2.0", "id": req_id, "result": {}})
        elif method == "tools/list":
            send_msg({"jsonrpc": "2.0", "id": req_id, "result": {"tools": TOOLS}})
        elif method == "tools/call":
            params = msg.get("params") or {}
            tname = params.get("name", "")
            targs = params.get("arguments") or {}
            try:
                output = call_tool(tname, targs)
                send_msg(
                    {
                        "jsonrpc": "2.0",
                        "id": req_id,
                        "result": {"content": [{"type": "text", "text": output}], "isError": False},
                    }
                )
            except Exception as exc:
                send_msg(
                    {
                        "jsonrpc": "2.0",
                        "id": req_id,
                        "result": {
                            "content": [{"type": "text", "text": f"Tool error ({tname}): {exc}"}],
                            "isError": True,
                        },
                    }
                )
        elif req_id is not None:
            send_msg(
                {
                    "jsonrpc": "2.0",
                    "id": req_id,
                    "error": {"code": -32601, "message": f"Method not found: {method}"},
                }
            )


if __name__ == "__main__":
    main()
