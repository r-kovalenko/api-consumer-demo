import asyncio
import hashlib
import json
from pathlib import Path

import pytest
from jsonschema import validate
from test_consumer_mcp import connected

from app import dependency_evidence as deps
from app import mcp_server as mcp
from app.repository_evidence import RepositoryEvidence


@pytest.fixture
def metadata(tmp_path):
    (tmp_path / "pyproject.toml").write_text(
        '[project]\ndependencies = ["demo>=1"]\n'
        '[project.optional-dependencies]\ndev = ["pytest>=9"]\n',
        encoding="utf-8",
    )
    (tmp_path / "requirements-runtime.txt").write_text(
        '# generated\ndemo==1.2 ; python_version >= "3.12"\n', encoding="utf-8"
    )
    (tmp_path / "requirements-dev.txt").write_text("demo==1.2\npytest==9.2.0\n", encoding="utf-8")
    return tmp_path


def call(root, **args):
    return mcp.call_evidence(
        RepositoryEvidence({"consumer": root}),
        "list_dependencies",
        {"repository": "consumer", **args},
    )


def test_protocol_metadata_and_exact_provenance(metadata):
    async def scenario():
        async with connected(metadata) as client:
            tool = next(
                t for t in (await client.list_tools()).tools if t.name == "list_dependencies"
            )
            for group in ("runtime", "dev"):
                result = await client.call_tool(
                    "list_dependencies", {"repository": "consumer", "group": group}
                )
                assert not result.is_error
                validate(result.structured_content, tool.output_schema)
                assert json.loads(result.content[0].text) == result.structured_content
                data = result.structured_content["data"]
                assert data["declared"] == (
                    ["demo>=1"] if group == "runtime" else ["demo>=1", "pytest>=9"]
                )
                for source in data["sources"]:
                    assert (
                        source["sha256"]
                        == hashlib.sha256((metadata / source["path"]).read_bytes()).hexdigest()
                    )
                if group == "runtime":
                    assert data["locked"] == [
                        {"name": "demo", "version": "1.2", "marker": 'python_version >= "3.12"'}
                    ]

    asyncio.run(scenario())


@pytest.mark.parametrize(
    "content",
    [
        "[bad",
        "project=4",
        "[project]\ndependencies='demo'",
        "[project]\ndependencies=[4]",
        '[project]\ndependencies=["demo @ https://example.com/private.whl"]',
        '[project]\ndependencies=[]\ndynamic=["dependencies"]',
        "[project]\ndependencies=[]\ndynamic=4",
    ],
)
def test_malformed_project_fails_closed(metadata, content):
    (metadata / "pyproject.toml").write_text(content, encoding="utf-8")
    result = call(metadata)
    assert result.structured_content == {"error": {"code": "invalid_metadata"}}
    assert str(metadata) not in str(result)


@pytest.mark.parametrize(
    "line",
    [
        "",
        "--index-url https://example.com/private",
        "-r another.txt",
        "-e .",
        "demo @ https://example.com/a.whl",
        "demo>=1",
        "demo==1.*",
        "demo==notaversion",
        "demo[extra]==1",
        "demo==1\ndemo==2",
        "Demo_Name==1\ndemo-name==1",
        "demo==1 ; broken marker",
    ],
)
def test_malformed_lock_protocol_errors(metadata, line):
    (metadata / "requirements-runtime.txt").write_text(line, encoding="utf-8")

    async def scenario():
        async with connected(metadata) as client:
            result = await client.call_tool("list_dependencies", {"repository": "consumer"})
            assert result.is_error
            assert result.structured_content == {"error": {"code": "invalid_metadata"}}

    asyncio.run(scenario())


@pytest.mark.parametrize(
    "args", [{"group": "../../.env"}, {"group": "test"}, {"path": ".env"}, {"command": "pip list"}]
)
def test_unknown_inputs_rejected(metadata, args):
    assert call(metadata, **args).structured_content == {"error": {"code": "invalid_arguments"}}


def test_missing_oversized_and_linked_metadata(metadata):
    lock = metadata / "requirements-runtime.txt"
    lock.unlink()
    assert call(metadata).structured_content == {"error": {"code": "repository_unavailable"}}
    lock.write_bytes(b"x" * (256 * 1024 + 1))
    assert call(metadata).structured_content == {"error": {"code": "file_too_large"}}
    lock.unlink()
    try:
        lock.symlink_to(metadata / "requirements-dev.txt")
    except OSError:
        pytest.skip("Symlink creation requires privileges; tested on Linux CI")
    assert call(metadata).structured_content == {"error": {"code": "path_not_allowed"}}


def test_no_installed_environment_or_resolver_queries(metadata, monkeypatch):
    import importlib.metadata
    import subprocess

    def forbidden(*args, **kwargs):
        raise AssertionError("Dependency operation must read metadata only")

    monkeypatch.setattr(subprocess, "run", forbidden)
    monkeypatch.setattr(importlib.metadata, "distributions", forbidden)
    assert not call(metadata).is_error
    original = call(metadata).structured_content["data"]["sources"][1]["sha256"]
    (metadata / "requirements-runtime.txt").write_text("demo==2.0\n", encoding="utf-8")
    assert call(metadata).structured_content["data"]["sources"][1]["sha256"] != original


def test_dependency_deadline_and_output_limits(metadata, monkeypatch):
    monkeypatch.setattr(deps, "TIMEOUT_SECONDS", 0)
    assert call(metadata).structured_content == {"error": {"code": "timeout"}}
    monkeypatch.setattr(deps, "TIMEOUT_SECONDS", 5)
    monkeypatch.setattr(mcp, "MAX_RESPONSE_BYTES", 32)
    assert call(metadata).structured_content == {"error": {"code": "response_too_large"}}


def test_real_project_has_declared_and_locked_sdk():
    result = call(Path(__file__).resolve().parents[1])
    assert not result.is_error
    assert "mcp" in {item["name"] for item in result.structured_content["data"]["locked"]}


def test_missing_installed_snapshot_cannot_scan_package_directory(tmp_path, monkeypatch):
    monkeypatch.setattr(mcp, "__file__", str(tmp_path / "site-packages/app/mcp_server.py"))
    with pytest.raises(ValueError, match="Consumer evidence snapshot is unavailable"):
        mcp.create_server()
