#!/usr/bin/env python3
"""Minimal streamable-HTTP MCP client for the local ROCprofGUI server (127.0.0.1:8765).

Adapted from tools/c2/casper-profwin-20261214/mcp_http.py. Difference: the tool-name map
is now read from the server's own tools/list instead of being hard-coded, because the
current build advertises the plain names ('capture_open') while the older one and the pi
mcpgw front-end use the 'rocprofgui_'-prefixed form. Both spellings are resolved here.
"""
import json, os, urllib.request

URL = "http://127.0.0.1:8765/mcp"


class Mcp:
    def __init__(self, url=URL, token=None):
        self.url = url
        self.token = token or open(os.path.expanduser("~/.rocprofgui/mcp/token")).read().strip()
        self.sid = None
        self.proto = None
        init = self._post({"jsonrpc": "2.0", "id": 1, "method": "initialize",
                           "params": {"protocolVersion": "2025-06-18", "capabilities": {},
                                      "clientInfo": {"name": "refbase-w2c", "version": "1"}}})
        self._post({"jsonrpc": "2.0", "method": "notifications/initialized"})
        # Resolve the advertised tool names (both plain and prefixed spellings).
        listed = self._post({"jsonrpc": "2.0", "id": 2, "method": "tools/list"})
        names = {t["name"] for t in listed.get("result", {}).get("tools", [])}
        self.names = {}
        for short in ("workspace", "capture_open", "capture_query", "capture_analyze",
                      "capture_close", "capture_export"):
            for cand in (short, "rocprofgui_" + short):
                if cand in names:
                    self.names[short] = cand
                    break

    def _post(self, obj):
        hdr = {"Authorization": "Bearer " + self.token,
               "content-type": "application/json",
               "accept": "application/json, text/event-stream"}
        if self.sid:
            hdr["Mcp-Session-Id"] = self.sid
        if self.proto:
            hdr["MCP-Protocol-Version"] = self.proto
        req = urllib.request.Request(self.url, data=json.dumps(obj).encode(), headers=hdr)
        with urllib.request.urlopen(req, timeout=1800) as r:
            if r.headers.get("Mcp-Session-Id"):
                self.sid = r.headers["Mcp-Session-Id"]
            body = r.read().decode()
        msg = None
        if body.lstrip().startswith("{"):
            msg = json.loads(body)
        else:
            for line in body.splitlines():
                if line.startswith("data:"):
                    msg = json.loads(line[5:].strip())
        if msg and "result" in msg and isinstance(msg["result"], dict):
            self.proto = self.proto or (msg["result"].get("protocolVersion") or "2025-06-18")
        if msg and "error" in msg:
            raise RuntimeError("MCP error for %s: %s" % (obj.get("method"), json.dumps(msg["error"])))
        return msg

    def call(self, name, arguments):
        """Call a tool by short name; return the parsed JSON payload of its text result."""
        resp = self._post({"jsonrpc": "2.0", "id": 9, "method": "tools/call",
                           "params": {"name": self.names[name], "arguments": arguments}})
        result = resp["result"]
        if result.get("isError"):
            raise RuntimeError("tool %s error: %s" % (name, json.dumps(result)[:500]))
        text = "".join(c.get("text", "") for c in result.get("content", []) if c.get("type") == "text")
        try:
            return json.loads(text)
        except ValueError:
            return {"_raw": text}


if __name__ == "__main__":
    import sys
    m = Mcp()
    print(json.dumps({k: v for k, v in m.names.items()}, indent=1), file=sys.stderr)
