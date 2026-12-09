"""Exact evidence from allowlisted, locally trusted checkouts; never execute file content."""

import hashlib
import json
import os
import stat
import time
from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

MAX_FILE_BYTES = 256 * 1024
MAX_CORPUS_BYTES = 8 * 1024 * 1024
MAX_ENTRIES = 5000
MAX_FILES = 1000
TIMEOUT_SECONDS = 5
EXTENSIONS = {".py", ".js", ".ts", ".tsx", ".jsx", ".go", ".java", ".cs", ".php", ".rb", ".rs"}
EXCLUDED_DIRS = {"node_modules", "vendor", "dist", "build", "__pycache__", "venv", "coverage"}


class EvidenceError(ValueError):
    def __init__(self, code: str):
        self.code = code
        super().__init__(code)


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


def relative_path(value: str) -> str:
    if value and (
        "\\" in value
        or ":" in value
        or any(part in {"", ".", ".."} or part.endswith((".", " ")) for part in value.split("/"))
        or any(
            ord(char) < 32 or ord(char) == 127 or 0xD800 <= ord(char) <= 0xDFFF for char in value
        )
    ):
        raise ValueError("Use a repository-relative POSIX path")
    return value


class SearchInput(StrictModel):
    repository: str = Field(pattern=r"^[A-Za-z0-9_-]{1,64}$")
    query: str = Field(min_length=1, max_length=200)
    scope: str = Field(default="", max_length=500)
    limit: int = Field(default=50, ge=1, le=100, strict=True)

    @field_validator("scope")
    @classmethod
    def safe_scope(cls, value):
        return relative_path(value)

    @field_validator("query")
    @classmethod
    def single_line(cls, value):
        if not value.strip() or any(
            ord(char) < 32 or ord(char) == 127 or 0xD800 <= ord(char) <= 0xDFFF for char in value
        ):
            raise ValueError("Use a nonempty single-line literal")
        return value


class FileInput(StrictModel):
    repository: str = Field(pattern=r"^[A-Za-z0-9_-]{1,64}$")
    path: str = Field(min_length=1, max_length=500)
    start_line: int = Field(default=1, ge=1, strict=True)
    end_line: int = Field(default=200, ge=1, strict=True)

    @field_validator("path")
    @classmethod
    def safe_path(cls, value):
        return relative_path(value)

    @model_validator(mode="after")
    def bounded_range(self):
        if self.end_line < self.start_line or self.end_line - self.start_line >= 200:
            raise ValueError("Request at most 200 consecutive lines")
        return self


class Hit(StrictModel):
    id: str
    repository: str
    path: str
    line: int = Field(ge=1)
    snippet: str
    snippet_start_column: int = Field(ge=1)
    snippet_truncated: bool
    file_sha256: str


class SearchEvidence(StrictModel):
    repository: str
    query: str
    scope: str
    hits: list[Hit]
    truncated: bool
    searched_files: int
    skipped_entries: int


class FileLine(StrictModel):
    line: int = Field(ge=1)
    text: str


class FileEvidence(StrictModel):
    repository: str
    path: str
    file_sha256: str
    total_lines: int
    lines: list[FileLine]
    truncated: bool


def excluded(path: Path) -> bool:
    name = path.name.lower()
    return (
        name.startswith(".")
        or name in EXCLUDED_DIRS
        or any(
            word in name
            for word in ("secret", "credential", "password", "private_key", "id_rsa", "id_ed25519")
        )
    )


def linked(info) -> bool:
    return stat.S_ISLNK(info.st_mode) or bool(getattr(info, "st_file_attributes", 0) & 0x400)


def check_deadline(deadline):
    if time.monotonic() >= deadline:
        raise EvidenceError("timeout")


def safe_path(root: Path, relative: str) -> Path:
    path = root
    for part in relative.split("/") if relative else ():
        path /= part
        if excluded(path) or linked(path.lstat()):
            raise EvidenceError("path_not_allowed")
    if not path.resolve().is_relative_to(root):
        raise EvidenceError("path_not_allowed")
    return path


def read_source(root: Path, path: Path, deadline: float) -> tuple[str, str]:
    return read_text(root, path, deadline, EXTENSIONS)


def read_text(root: Path, path: Path, deadline: float, extensions: set[str]) -> tuple[str, str]:
    check_deadline(deadline)
    safe_path(root, path.relative_to(root).as_posix())
    info = path.lstat()
    if (
        not stat.S_ISREG(info.st_mode)
        or info.st_nlink != 1
        or path.suffix.lower() not in extensions
    ):
        raise EvidenceError("path_not_allowed")
    if info.st_size > MAX_FILE_BYTES:
        raise EvidenceError("file_too_large")
    descriptor = os.open(
        path,
        os.O_RDONLY
        | getattr(os, "O_NOFOLLOW", 0)
        | getattr(os, "O_BINARY", 0)
        | getattr(os, "O_NONBLOCK", 0),
    )
    with os.fdopen(descriptor, "rb") as stream:
        opened = os.fstat(stream.fileno())
        if (
            not stat.S_ISREG(opened.st_mode)
            or opened.st_nlink != 1
            or (opened.st_dev, opened.st_ino) != (info.st_dev, info.st_ino)
        ):
            raise EvidenceError("repository_changed")
        data = stream.read(MAX_FILE_BYTES + 1)
    safe_path(root, path.relative_to(root).as_posix())
    after = path.stat()
    if (
        len(data) > MAX_FILE_BYTES
        or len(data) != info.st_size
        or (after.st_dev, after.st_ino, after.st_mtime_ns, after.st_size)
        != (info.st_dev, info.st_ino, info.st_mtime_ns, info.st_size)
    ):
        raise EvidenceError("repository_changed")
    check_deadline(deadline)
    try:
        content = data.decode("utf-8")
    except UnicodeDecodeError:
        raise EvidenceError("unsupported_file") from None
    if "\0" in content:
        raise EvidenceError("unsupported_file")
    return content, hashlib.sha256(data).hexdigest()


class RepositoryEvidence:
    """Repository IDs and absolute roots are host configuration, never tool arguments."""

    def __init__(self, repositories: dict[str, Path]):
        self.repositories = dict(repositories)

    def root(self, repository: str) -> Path:
        path = self.repositories.get(repository)
        if path is None:
            raise EvidenceError("unknown_repository")
        if not path.is_absolute() or linked(path.lstat()) or not path.is_dir():
            raise EvidenceError("invalid_repository")
        return path.resolve()

    def get_file(self, request: FileInput) -> FileEvidence:
        try:
            deadline = time.monotonic() + TIMEOUT_SECONDS
            root = self.root(request.repository)
            path = safe_path(root, request.path)
            content, fingerprint = read_source(root, path, deadline)
            lines = content.splitlines()
            if request.start_line > max(1, len(lines)):
                raise EvidenceError("invalid_range")
            return FileEvidence(
                repository=request.repository,
                path=request.path,
                file_sha256=fingerprint,
                total_lines=len(lines),
                lines=[
                    FileLine(line=i + 1, text=lines[i])
                    for i in range(request.start_line - 1, min(request.end_line, len(lines)))
                ],
                truncated=request.start_line > 1 or request.end_line < len(lines),
            )
        except OSError:
            raise EvidenceError("repository_unavailable") from None

    def search_code(self, request: SearchInput) -> SearchEvidence:
        try:
            deadline = time.monotonic() + TIMEOUT_SECONDS
            root = self.root(request.repository)
            pending = [safe_path(root, request.scope)]
            hits = []
            entries = files = total = skipped = 0
            truncated = False
            while pending:
                check_deadline(deadline)
                path = pending.pop()
                entries += 1
                if entries > MAX_ENTRIES:
                    raise EvidenceError("corpus_limit")
                info = path.lstat()
                if path != root and (excluded(path) or linked(info)):
                    skipped += 1
                    continue
                safe_path(root, path.relative_to(root).as_posix() if path != root else "")
                if stat.S_ISDIR(info.st_mode):
                    children = []
                    with os.scandir(path) as iterator:
                        for child in iterator:
                            check_deadline(deadline)
                            if entries + len(pending) + len(children) >= MAX_ENTRIES:
                                raise EvidenceError("corpus_limit")
                            children.append(Path(child.path))
                    pending.extend(sorted(children, reverse=True))
                    continue
                try:
                    content, fingerprint = read_source(root, path, deadline)
                except EvidenceError as error:
                    if error.code not in {"path_not_allowed", "file_too_large", "unsupported_file"}:
                        raise
                    skipped += 1
                    continue
                files += 1
                total += info.st_size
                if files > MAX_FILES or total > MAX_CORPUS_BYTES:
                    raise EvidenceError("corpus_limit")
                relative = path.relative_to(root).as_posix()
                for number, line in enumerate(content.splitlines(), 1):
                    check_deadline(deadline)
                    column = line.find(request.query)
                    if column < 0:
                        continue
                    if len(hits) >= request.limit:
                        truncated = True
                        continue
                    start = max(0, column - 200)
                    identity = json.dumps([request.repository, relative, fingerprint, number])
                    hits.append(
                        Hit(
                            id=hashlib.sha256(identity.encode()).hexdigest(),
                            repository=request.repository,
                            path=relative,
                            line=number,
                            snippet=line[start : start + 1000],
                            snippet_start_column=start + 1,
                            snippet_truncated=start > 0 or len(line) > start + 1000,
                            file_sha256=fingerprint,
                        )
                    )
            return SearchEvidence(
                repository=request.repository,
                query=request.query,
                scope=request.scope,
                hits=hits,
                truncated=truncated,
                searched_files=files,
                skipped_entries=skipped,
            )
        except OSError:
            raise EvidenceError("repository_unavailable") from None
