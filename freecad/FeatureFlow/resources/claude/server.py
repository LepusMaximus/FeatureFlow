# SPDX-License-Identifier: LGPL-2.1-or-later
"""The part the Claude app starts: an MCP server that hands each request to FreeCAD.

It uses only Python's standard library. FreeCAD writes the connection file (first argument)
while the user has the connection switched on; it holds a local port and a secret.
"""
import json
import os
import socket
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
VERSIONS = ("2025-06-18", "2025-03-26", "2024-11-05")
OFF = ("FreeCAD is not connected. Ask the user to open FreeCAD, choose the FeatureFlow workbench "
       "and click the Claude button at the right of its command bar.")


def ask_freecad(connection_file, tool, arguments):
    try:
        with open(connection_file, encoding="utf-8") as file:
            link = json.load(file)
        with socket.create_connection(("127.0.0.1", link["port"]), timeout=5) as connection:
            connection.settimeout(300)  # a large model may take long to recompute
            request = {"token": link["token"], "tool": tool, "arguments": arguments}
            connection.sendall(json.dumps(request).encode() + b"\n")
            answer = b""
            while not answer.endswith(b"\n"):
                part = connection.recv(65536)
                if not part:
                    raise OSError("closed")
                answer += part
        return json.loads(answer)
    except socket.timeout:
        return error("FreeCAD did not answer in time. It may still be calculating.")
    except (OSError, ValueError, KeyError):
        return error(OFF)


def error(text):
    return {"content": [{"type": "text", "text": text}], "isError": True}


def answer(message, about, connection_file):
    """The result for one request; raises KeyError for an unknown method."""
    method, params = message["method"], message.get("params") or {}
    if method == "initialize":
        wanted = params.get("protocolVersion")
        return {"protocolVersion": wanted if wanted in VERSIONS else VERSIONS[0],
                "capabilities": {"tools": {}},
                "serverInfo": {"name": "FeatureFlow for FreeCAD", "version": about["version"]},
                "instructions": about["instructions"]}
    if method == "ping":
        return {}
    if method == "tools/list":
        return {"tools": about["tools"]}
    if method == "tools/call":
        return ask_freecad(connection_file, params.get("name"), params.get("arguments") or {})
    raise KeyError(method)


def main():
    with open(os.path.join(HERE, "tools.json"), encoding="utf-8") as file:
        about = json.load(file)
    sys.stdin.reconfigure(encoding="utf-8")
    sys.stdout.reconfigure(encoding="utf-8", newline="\n")
    for line in sys.stdin:
        reply = {"jsonrpc": "2.0", "id": None}
        try:
            message = json.loads(line)
            if not isinstance(message, dict) or "id" not in message or "method" not in message:
                continue  # a notification needs no answer
            reply["id"] = message["id"]
            reply["result"] = answer(message, about, sys.argv[1])
        except KeyError as unknown:
            reply["error"] = {"code": -32601, "message": f"Unknown method {unknown}"}
        except ValueError:
            reply["error"] = {"code": -32700, "message": "Not valid JSON"}
        print(json.dumps(reply), flush=True)


if __name__ == "__main__":
    main()
