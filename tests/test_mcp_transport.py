import asyncio
import io
import subprocess
import sys
from pathlib import Path

import pytest

from app.mcp_server import MAX_REQUEST_BYTES, BoundedInput

ROOT = Path(__file__).resolve().parents[1]


@pytest.mark.parametrize("data", [b"x" * (MAX_REQUEST_BYTES + 1), b"\xff\n", b""])
def test_invalid_frames_close(data):
    async def scenario():
        with pytest.raises(StopAsyncIteration):
            await anext(BoundedInput(io.BytesIO(data)))

    asyncio.run(scenario())


def test_frame_boundary():
    data = b"x" * (MAX_REQUEST_BYTES - 1) + b"\n"
    assert asyncio.run(anext(BoundedInput(io.BytesIO(data)))) == data.decode()


def test_real_process_protocol_and_shutdown():
    result = subprocess.run(
        [sys.executable, "scripts/smoke_consumer_mcp.py"],
        cwd=ROOT,
        capture_output=True,
        text=True,
        timeout=90,
    )
    assert result.returncode == 0, result.stdout + result.stderr


@pytest.mark.parametrize("frame", [b"", b"\xff\n", b"x" * (MAX_REQUEST_BYTES + 1)])
def test_process_exits_on_eof_and_rejected_frames(frame):
    result = subprocess.run(
        [sys.executable, "-m", "app.mcp_server"],
        input=frame,
        cwd=ROOT,
        capture_output=True,
        check=True,
        timeout=45,
    )
    assert result.stdout == b""
