"""Tests for WebTools, MCPClient (real stdio JSON-RPC), and ToolExecutor registry."""

import sys
from pathlib import Path
import httpx

from quantro.tools.web import WebTools, html_to_markdown
from quantro.tools.mcp import MCPClient
from quantro.tools.registry import ToolExecutor, TOOLS_SCHEMA


def test_html_to_markdown_cleans_and_unescapes():
    raw = """
    <html><head><style>.x{color:red}</style><script>alert(1)</script></head>
    <body>
      <nav>Skip me</nav>
      <h1>Quantro &amp; Docs</h1>
      <p>Use <code>a &lt; b</code> &amp; <a href="https://example.com">Link</a>.</p>
      <ul><li>Item &quot;1&quot;</li></ul>
    </body></html>
    """
    md = html_to_markdown(raw)
    assert "alert(1)" not in md
    assert "Skip me" not in md
    assert "# Quantro & Docs" in md
    assert "`a < b`" in md
    assert "[Link](https://example.com)" in md
    assert '* Item "1"' in md


def test_web_tools_validation_and_mocked_fetch_search(monkeypatch):
    web = WebTools()

    assert web.web_fetch("ftp://example.com")["success"] is False
    assert web.web_fetch("https://")["success"] is False
    assert web.web_search("   ")["success"] is False

    ddg_html = (
        '<div class="result__body">'
        '<a class="result__a" href="https://duckduckgo.com/l/?uddg=https%3A%2F%2Fdocs.python.org%2F3%2F">Python &amp; Docs</a>'
        '<a class="result__snippet">Official &lt;Python&gt; reference</a>'
        "</div></div>"
    )

    def handler(request: httpx.Request) -> httpx.Response:
        if "duckduckgo.com" in str(request.url):
            return httpx.Response(200, text=ddg_html)
        if "missing" in str(request.url):
            return httpx.Response(404, text="Not found")
        return httpx.Response(200, text="<h1>Title</h1><p>" + ("x" * 10000) + "</p>")

    transport = httpx.MockTransport(handler)
    orig_client = httpx.Client

    def mock_client(*args, **kwargs):
        kwargs["transport"] = transport
        return orig_client(*args, **kwargs)

    monkeypatch.setattr(httpx, "Client", mock_client)

    fetched = web.web_fetch("https://example.com/docs")
    assert fetched["success"] is True
    assert fetched["truncated"] is True
    assert "# Title" in fetched["content"]

    missing = web.web_fetch("https://example.com/missing")
    assert missing["success"] is False and missing["status_code"] == 404

    searched = web.web_search("python docs", max_results=3)
    assert searched["success"] is True
    assert searched["results_count"] == 1
    assert searched["results"][0]["url"] == "https://docs.python.org/3/"
    assert searched["results"][0]["title"] == "Python & Docs"
    assert searched["results"][0]["snippet"] == "Official <Python> reference"


def test_mcp_client_real_stdio_jsonrpc_and_timeout(tmp_path: Path):
    server_script = tmp_path / "mock_mcp.py"
    server_script.write_text(
        """
import json, sys, time
req = json.loads(sys.stdin.readline())
tool = req["params"]["name"]
args = req["params"]["arguments"]
if tool == "echo":
    print(json.dumps({"jsonrpc": "2.0", "id": 1, "result": {"echo": args}}))
elif tool == "fail_rpc":
    print(json.dumps({"jsonrpc": "2.0", "id": 1, "error": {"code": -32000, "message": "boom"}}))
elif tool == "hang":
    time.sleep(10)
elif tool == "crash":
    sys.stderr.write("fatal stderr\\n")
    sys.exit(2)
""",
        encoding="utf-8",
    )

    client = MCPClient(servers={"local": {"command": sys.executable, "args": [str(server_script)]}})
    assert len(client.list_servers()) == 1

    ok = client.call_tool("local", "echo", {"msg": "hello"})
    assert ok["success"] is True
    assert ok["result"] == {"echo": {"msg": "hello"}}

    rpc_err = client.call_tool("local", "fail_rpc", {})
    assert rpc_err["success"] is False and rpc_err["error"]["message"] == "boom"

    crashed = client.call_tool("local", "crash", {})
    assert crashed["success"] is False and crashed["exit_code"] == 2

    timed_out = client.call_tool("local", "hang", {}, timeout=1)
    assert timed_out["success"] is False and "timed out" in timed_out["error"]

    unknown = client.call_tool("missing_server", "echo", {})
    assert unknown["success"] is False


def test_tool_registry_schema_parity(tmp_path: Path):
    schema_names = [t["function"]["name"] for t in TOOLS_SCHEMA]
    assert len(schema_names) == len(set(schema_names)) == 15
    assert "list_background_jobs" in schema_names

    dispatch_schema = next(t for t in TOOLS_SCHEMA if t["function"]["name"] == "dispatch_agent")
    assert "omni" in dispatch_schema["function"]["parameters"]["properties"]["role"]["enum"]

    executor = ToolExecutor(tmp_path)
    unknown = executor.dispatch("nonexistent_tool", {})
    assert unknown["success"] is False
    assert "Unknown tool" in unknown["error"]
