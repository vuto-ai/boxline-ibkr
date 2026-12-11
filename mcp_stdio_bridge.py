#!/usr/bin/env python3
"""
Boxline IBKR MCP Stdio-to-Streamable-HTTP Bridge.
Connects any stdio MCP client (Claude Desktop, Cursor, Glama Docker inspect)
to the live unauthenticated Boxline remote MCP server at https://useboxline.com/api/mcp.
Strictly read-only pricing & analytics; zero IBKR credentials or order transmission.
"""

import json
import os
import sys
import urllib.error
import urllib.request

MCP_URL = os.environ.get("BOXLINE_MCP_URL", "https://useboxline.com/api/mcp")


def forward(payload: str) -> str | None:
    req = urllib.request.Request(
        MCP_URL,
        data=payload.encode("utf-8"),
        headers={
            "Content-Type": "application/json",
            "Accept": "application/json, text/event-stream",
            "User-Agent": "boxline-mcp-stdio/2.3.2",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=20) as resp:
            body = resp.read().decode("utf-8", "ignore").strip()
            return body or None
    except urllib.error.HTTPError as err:
        raw = err.read().decode("utf-8", "ignore")
        try:
            msg = json.loads(payload)
            req_id = msg.get("id")
        except Exception:
            req_id = None
        if req_id is None:
            return None
        return json.dumps({
            "jsonrpc": "2.0",
            "id": req_id,
            "error": {"code": -32000, "message": f"Upstream HTTP {err.code}: {raw[:200]}"},
        })


def main() -> None:
    for line in sys.stdin:
        text = line.strip()
        if not text:
            continue
        reply = forward(text)
        if reply:
            sys.stdout.write(reply + "\n")
            sys.stdout.flush()


if __name__ == "__main__":
    main()
