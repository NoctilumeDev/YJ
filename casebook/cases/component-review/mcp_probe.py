"""Read the Chinese order demo over stdio using the installed MCP extra. Save its UI in a new file."""
from __future__ import annotations

import argparse
import asyncio
from hashlib import sha256
import json
from pathlib import Path
import sys

from mcp import Client, StdioServerParameters


def require(ok, label):
    if not ok:
        raise ValueError(label)


async def probe(path, output, language):
    data = path.read_bytes()
    pin = sha256(data).hexdigest()
    params = StdioServerParameters(command=sys.executable, args=[
        "-I", "-B", "-X", "utf8", "-m", "yanji.mcp", "--lang", language, "--page", str(path), "--sha256", pin])
    async with Client(params) as client:
        tools = {t.name: t.model_dump(by_alias=True) for t in (await client.list_tools()).tools}
        require(set(tools) == {"open_dossier", "read_record", "inspect_scope", "trace_checker"}, "tools")
        for name, tool in tools.items():
            require(tool["annotations"]["readOnlyHint"] and not tool["annotations"]["destructiveHint"], name)
            require(tool["inputSchema"]["additionalProperties"] is False, name)
            require(("ui" in (tool.get("_meta") or {})) == (name == "open_dossier"), name)

        async def call(name, args):
            result = await client.call_tool(name, args)
            require(not result.is_error, name)
            return result.content[0].text

        async def rows(node):
            offset = 0
            while offset is not None:
                body = json.loads(await call("inspect_scope", dict(node=node, component="checker", offset=offset)))
                require(body["snapshot_sha256"] == pin and body["scope"]["id"] == node, "wrong snapshot")
                yield body
                offset = body["entries"]["next_offset"]

        async def find(node, kind, predicate):
            item, = [r["data"] async for b in rows(node) for r in b["entries"]["items"]
                     if r["kind"] == kind and predicate(r["data"])]
            return item

        run = await find("task/stock", "child", lambda r: r["kind"] == "attempt")
        require(run["source_verdict"] == "PASS" and run["decisions_here"][0]["decision"] == "hold", "decision")
        record = await find(run["id"], "record", lambda r: r["name"].endswith("/readback.json"))
        lookup = dict(node=run["id"], file_id=record["file_id"], sha256=record["sha256"],
                      pointer="/orders", snapshot_sha256=pin)
        reply = json.loads(await call("read_record", lookup))
        orders = json.loads(reply["text"]["items"])
        require(orders == [["A-410", 1], ["A-410", 2]], "order records")
        probes = [
            ("inspect_scope", {"node_id": "missing"}), ("inspect_scope", {"offset": True}),
            ("inspect_scope", {"offset": "1"}), ("open_dossier", {"path": "../other"}),
            ("trace_checker", {"version": "0000"}), ("read_record", dict(lookup, pointer="/absent")),
            ("read_record", dict(lookup, node="task/retry")), ("read_record", dict(lookup, sha256="0" * 64)),
            ("read_record", dict(lookup, snapshot_sha256="e" * 64)),
        ]
        for name, args in probes:
            require((await client.call_tool(name, args)).is_error, (name, args))
        require(pin in await call("open_dossier", {}), "entry")
        uri = tools["open_dossier"]["_meta"]["ui"]["resourceUri"]
        item, = (await client.read_resource(uri)).contents
        html = item.text.encode()
        require(item.mime_type == "text/html;profile=mcp-app", "MIME")
        require(uri == "ui://yanji/" + sha256(html).hexdigest() + ".html", "resource")
        require(path.read_bytes() == data, "dossier changed")
        with output.open("xb") as target:
            target.write(html)
    return dict(tools=sorted(tools), lookup=lookup, orders=orders, uri=uri, rejected=len(probes), lang=language)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("demo", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--lang", default="zh", choices=["en", "zh"])
    args = parser.parse_args()
    result = asyncio.run(probe(args.demo.resolve() / "guide/index.html", args.output, args.lang))
    print(json.dumps(result))


if __name__ == "__main__":
    main()
