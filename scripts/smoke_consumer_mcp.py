"""Synthetic protocol client for a trusted local Python executable or container image."""

import argparse
import asyncio
import os
import subprocess
import sys
import uuid

import anyio
from mcp import ClientSession
from mcp.client.stdio import StdioServerParameters, stdio_client


async def smoke(image=None):
    container = "consumer-mcp-smoke-" + uuid.uuid4().hex[:12]
    if image:
        parameters = StdioServerParameters(
            command="docker",
            args=[
                "run",
                "--rm",
                "--name",
                container,
                "-i",
                "--network=none",
                "--read-only",
                "--cap-drop=ALL",
                "--security-opt=no-new-privileges",
                "--pids-limit=64",
                "--memory=256m",
                "--cpus=1",
                image,
                "python",
                "-m",
                "app.mcp_server",
            ],
        )
    else:
        parameters = StdioServerParameters(
            command=sys.executable,
            args=["-m", "app.mcp_server"],
            env={"PYTHONPATH": os.environ.get("PYTHONPATH", "")},
        )
    try:
        await exercise(parameters)
    finally:
        if image:
            subprocess.run(
                ["docker", "rm", "-f", container], capture_output=True, timeout=15, check=False
            )
    print("Consumer MCP discovery, three evidence operations, rejection and shutdown passed")


async def exercise(parameters):
    with anyio.fail_after(60):
        async with stdio_client(parameters) as streams:
            async with ClientSession(*streams, read_timeout_seconds=30) as client:
                await client.initialize()
                names = {tool.name for tool in (await client.list_tools()).tools}
                assert names == {"search_code", "get_file", "list_dependencies"}
                result = await client.call_tool(
                    "search_code", {"repository": "consumer", "query": "customers/", "scope": "app"}
                )
                assert not result.is_error
                hit = next(
                    h
                    for h in result.structured_content["data"]["hits"]
                    if h["path"] == "app/client.py"
                )
                result = await client.call_tool(
                    "get_file",
                    {
                        "repository": "consumer",
                        "path": hit["path"],
                        "start_line": hit["line"],
                        "end_line": hit["line"],
                    },
                )
                assert result.structured_content["data"]["file_sha256"] == hit["file_sha256"]
                assert result.structured_content["data"]["lines"][0]["text"] == hit["snippet"]
                for group in ("runtime", "dev"):
                    result = await client.call_tool(
                        "list_dependencies", {"repository": "consumer", "group": group}
                    )
                    assert not result.is_error
                    assert any(
                        item["name"] == "mcp"
                        for item in result.structured_content["data"]["locked"]
                    )
                    assert len(result.structured_content["data"]["sources"]) == 2
                for arguments in (
                    {"repository": "unknown"},
                    {"repository": "consumer", "path": ".env"},
                ):
                    result = await client.call_tool("list_dependencies", arguments)
                    assert result.is_error
                result = await client.call_tool(
                    "get_file", {"repository": "consumer", "path": "../outside.py"}
                )
                assert result.is_error
                result = await client.call_tool("write_file", {"version": "v1"})
                assert result.structured_content == {"error": {"code": "unknown_tool"}}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--image", help="Trusted locally built Docker image; never request input")
    asyncio.run(smoke(parser.parse_args().image))
