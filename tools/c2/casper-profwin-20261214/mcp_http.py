#!/usr/bin/env python3
"""Minimal streamable-HTTP MCP client for the local ROCprofGUI server (127.0.0.1:8765)."""
import json, os, urllib.request, urllib.error

class Mcp:
    def __init__(self, url="http://127.0.0.1:8765/mcp", token=None):
        self.url = url
        self.token = token or open(os.path.expanduser("~/.rocprofgui/mcp/token")).read().strip()
        self.sid = None
        self.proto = None
        self._post({"jsonrpc":"2.0","id":1,"method":"initialize",
                    "params":{"protocolVersion":"2025-06-18","capabilities":{},
                              "clientInfo":{"name":"profwin","version":"1"}}})
        self._post({"jsonrpc":"2.0","method":"notifications/initialized"})

    def _post(self, obj):
        hdr = {"Authorization": "Bearer " + self.token,
               "content-type": "application/json",
               "accept": "application/json, text/event-stream"}
        if self.sid: hdr["Mcp-Session-Id"] = self.sid
        if self.proto: hdr["MCP-Protocol-Version"] = self.proto
        req = urllib.request.Request(self.url, data=json.dumps(obj).encode(), headers=hdr)
        with urllib.request.urlopen(req, timeout=900) as r:
            if r.headers.get("Mcp-Session-Id"): self.sid = r.headers["Mcp-Session-Id"]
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
        return msg

    def call(self, name, arguments):
        return self._post({"jsonrpc":"2.0","id":9,"method":"tools/call",
                           "params":{"name":{"workspace":"rocprofgui_workspace",
                                             "capture_open":"rocprofgui_capture_open",
                                             "capture_query":"rocprofgui_capture_query",
                                             "capture_analyze":"rocprofgui_capture_analyze"}[name],
                                      "arguments":arguments}})
