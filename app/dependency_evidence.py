"""Read fixed dependency metadata; never invoke a resolver or evaluate project code."""

import time
import tomllib
from typing import Literal

from packaging.requirements import InvalidRequirement, Requirement
from packaging.utils import canonicalize_name
from packaging.version import InvalidVersion, Version
from pydantic import Field

from app.repository_evidence import (
    TIMEOUT_SECONDS,
    EvidenceError,
    RepositoryEvidence,
    StrictModel,
    check_deadline,
    read_text,
)


class DependencyInput(StrictModel):
    repository: str = Field(pattern=r"^[A-Za-z0-9_-]{1,64}$")
    group: Literal["runtime", "dev"] = "runtime"


class LockedDependency(StrictModel):
    name: str
    version: str
    marker: str | None


class Source(StrictModel):
    path: str
    sha256: str


class DependencyEvidence(StrictModel):
    repository: str
    group: str
    declared: list[str]
    locked: list[LockedDependency]
    sources: list[Source]


def parse_requirement(value):
    if not isinstance(value, str) or not 1 <= len(value) <= 500:
        raise EvidenceError("invalid_metadata")
    requirement = Requirement(value)
    if requirement.url:
        raise EvidenceError("invalid_metadata")
    return requirement


def list_dependencies(
    repository: RepositoryEvidence, request: DependencyInput
) -> DependencyEvidence:
    try:
        deadline = time.monotonic() + TIMEOUT_SECONDS
        root = repository.root(request.repository)
        metadata, project_hash = read_text(root, root / "pyproject.toml", deadline, {".toml"})
        project = tomllib.loads(metadata)["project"]
        if not isinstance(project, dict) or not isinstance(project.get("dynamic", []), list):
            raise EvidenceError("invalid_metadata")
        if "dependencies" in project.get("dynamic", []):
            raise EvidenceError("invalid_metadata")
        declared = project["dependencies"]
        if request.group == "dev":
            optional = project["optional-dependencies"]["dev"]
            if not isinstance(optional, list):
                raise EvidenceError("invalid_metadata")
            declared = declared + optional
        if not isinstance(declared, list) or len(declared) > 200:
            raise EvidenceError("invalid_metadata")
        for value in declared:
            parse_requirement(value)
        source = f"requirements-{request.group}.txt"
        content, lock_hash = read_text(root, root / source, deadline, {".txt"})
        locked, names = [], set()
        for line in content.splitlines():
            check_deadline(deadline)
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            requirement = parse_requirement(line)
            specs = list(requirement.specifier)
            name = canonicalize_name(requirement.name)
            if (
                requirement.extras
                or len(specs) != 1
                or specs[0].operator != "=="
                or name in names
                or len(locked) >= 500
            ):
                raise EvidenceError("invalid_metadata")
            Version(specs[0].version)
            names.add(name)
            locked.append(
                LockedDependency(
                    name=name,
                    version=specs[0].version,
                    marker=str(requirement.marker) if requirement.marker else None,
                )
            )
        if not locked:
            raise EvidenceError("invalid_metadata")
        return DependencyEvidence(
            repository=request.repository,
            group=request.group,
            declared=declared,
            locked=sorted(locked, key=lambda item: item.name),
            sources=[
                Source(path="pyproject.toml", sha256=project_hash),
                Source(path=source, sha256=lock_hash),
            ],
        )
    except OSError:
        raise EvidenceError("repository_unavailable") from None
    except (KeyError, TypeError, tomllib.TOMLDecodeError, InvalidRequirement, InvalidVersion):
        raise EvidenceError("invalid_metadata") from None
