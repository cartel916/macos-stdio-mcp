import json
import subprocess
import sys
from pathlib import Path

SERVER = Path(__file__).resolve().parent.parent / "macos_stdio_mcp.py"


def _rpc_exchange(messages: list[dict]) -> list[dict]:
    payload = "\n".join(json.dumps(m) for m in messages) + "\n"
    proc = subprocess.run(
        [sys.executable, str(SERVER)],
        input=payload,
        capture_output=True,
        text=True,
        timeout=10,
        check=True,
    )
    return [json.loads(line) for line in proc.stdout.strip().splitlines() if line.strip()]


def test_initialize_and_tools_list():
    responses = _rpc_exchange(
        [
            {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2025-06-18"}},
            {"jsonrpc": "2.0", "method": "notifications/initialized"},
            {"jsonrpc": "2.0", "id": 2, "method": "tools/list"},
        ]
    )
    assert len(responses) == 2
    assert responses[0]["result"]["protocolVersion"] == "2025-06-18"
    tool_names = {t["name"] for t in responses[1]["result"]["tools"]}
    assert {"mac_recent_files", "mac_list_dir", "mac_read_file", "mac_search", "mac_calc", "mac_system_info"} <= tool_names


def test_mac_calc_80_digit_precision():
    responses = _rpc_exchange(
        [
            {
                "jsonrpc": "2.0",
                "id": 10,
                "method": "tools/call",
                "params": {"name": "mac_calc", "arguments": {"expression": "12345678901234567890 * 98765432109876543210"}},
            }
        ]
    )
    res = responses[0]["result"]
    assert res["isError"] is False
    assert "1219326311370217952237463801111263526900" in res["content"][0]["text"]


def test_mac_calc_rejects_unsafe_ast():
    responses = _rpc_exchange(
        [
            {
                "jsonrpc": "2.0",
                "id": 11,
                "method": "tools/call",
                "params": {"name": "mac_calc", "arguments": {"expression": "__import__('os').system('echo nope')"}},
            }
        ]
    )
    assert responses[0]["result"]["isError"] is True


if __name__ == "__main__":
    test_initialize_and_tools_list()
    test_mac_calc_80_digit_precision()
    test_mac_calc_rejects_unsafe_ast()
    print("All MCP stdio protocol tests passed.")
