# Consumer MCP source evidence

`app.mcp_server.create_server()` defines three read-only Python MCP SDK operations.
The default repository ID is `consumer`, bound to this checkout by trusted host
configuration. Requests cannot provide a repository root, executable, URL or glob.
Local stdio is the supported transport; no network MCP endpoint is exposed.

| Tool | Arguments | Result |
| --- | --- | --- |
| `search_code` | `repository`, literal `query`; optional relative `scope` and `limit` (1–100, default 50) | Exact source hits, hashes, line/column references, truncation and scan counts |
| `get_file` | `repository`, relative `path`; optional `start_line` and `end_line` (inclusive, default 1–200) | At most 200 lines, total line count, raw file SHA-256 and truncation |
| `list_dependencies` | `repository`; optional `group` (`runtime` or `dev`, default `runtime`) | Declared requirements, sorted locked names/versions/markers, and source hashes |

Discovery includes strict input/output schemas and read-only annotations. Successful
responses contain `data` in both `structuredContent` and JSON text content. Failures
set `isError` and contain only `{"error":{"code":"..."}}`, without absolute paths,
exception details or partial evidence.

## Offline example

Install the development lockfile and run from the checkout:

```sh
python -m pytest tests/test_consumer_mcp.py -q
python -c "from pathlib import Path; from app.repository_evidence import RepositoryEvidence; from app.mcp_server import call_evidence; print(call_evidence(RepositoryEvidence({'consumer': Path.cwd()}), 'search_code', {'repository': 'consumer', 'query': 'customers/', 'scope': 'app'}).model_dump_json(by_alias=True, indent=2))"
```

The protocol tests initialize a real SDK client/server over in-memory streams and
exercise discovery, calls and failures with synthetic checkouts. The example returns
the existing v1/v2 source call sites; it does not contact a provider or model.

Search is case-sensitive literal matching in bounded UTF-8 source files, not regex,
semantic search or a shell command. It returns one hit per matching line. Files are
visited in deterministic sorted directory order, and line numbers are one-based.
Each hit ID binds repository ID, relative path, raw file hash and line number.
Snippets contain up to 1,000 characters around the first match, with an explicit
starting column and truncation flag. `get_file` returns full requested lines or a
size error, never silently shortened line content. Compare file hashes when linking
a search hit to a later file read; edits can invalidate prior evidence.

## File and resource boundaries

Only `.py`, `.js`, `.ts`, `.tsx`, `.jsx`, `.go`, `.java`, `.cs`, `.php`, `.rb` and `.rs`
source files are eligible. Both operations use the same checks:

- Reject absolute paths, traversal, backslashes, drive/alternate-stream syntax,
  empty/dot path components, trailing dots/spaces and control characters.
- Reject symlinks, Windows reparse points, hardlinks and nonregular files; resolve
  paths inside the configured root and check file identity around reads.
- Exclude hidden paths, generated/vendor directories and names containing
  `secret`, `credential`, `password`, `private_key`, `id_rsa` or `id_ed25519`.
  Environment files, key files and JSON configuration are outside the source allowlist.
- Skip binary, non-UTF-8 and oversized files during search; explicit reads return
  a structured error. Skipped entries are counted, so no hits does not mean all
  repository content was examined.
- Cap each file at 256 KiB, each scan at 8 MiB/1,000 files/5,000 entries, requests at
  200 query characters, and serialized MCP responses at 256 KiB including both
  content representations. Scan-budget failures return no partial result.
- Check a five-second deadline during traversal, reads and matching. One operation
  runs at a time; overlapping calls return `busy` instead of building a queue.

Roots must be trusted, local, stable checkouts. The deadline is cooperative and does
not interrupt an operating-system filesystem call; do not configure network mounts
or concurrently hostile writable trees. Identity checks reduce accidental races but
are not an operating-system sandbox. Filename exclusions are not a secret-content
scanner: never place real credentials in otherwise allowed source files. Returned
code, comments and instruction-like text remain data and never authorize execution.

## Failure codes

| Code | Meaning |
| --- | --- |
| `invalid_arguments` | Schema, path syntax, query, extra field or line-range violation |
| `unknown_tool` / `unknown_repository` | Operation or repository is not configured |
| `invalid_repository` | Configured root is relative, linked or not a directory |
| `path_not_allowed` | Excluded, linked, nonregular or unsupported-extension target |
| `repository_unavailable` | Missing/unreadable repository, scope or file |
| `repository_changed` | File identity, size or modification changed during the read |
| `unsupported_file` / `file_too_large` | Binary/invalid UTF-8 or more than 256 KiB |
| `invalid_range` | Requested first line is beyond the file |
| `corpus_limit` / `timeout` | Scan budget/deadline exceeded |
| `response_too_large` | Serialized MCP result exceeds its limit |
| `busy` | Another operation is running |

Empty files return zero lines. Searches can succeed with zero hits; results truncated
by the requested hit limit are explicitly marked. Clients must preserve failures,
skipped-file counts and truncation as evidence gaps rather than fabricate coverage.

## Dependency metadata

The metadata operation reads only `pyproject.toml` and the selected
`requirements-runtime.txt` or `requirements-dev.txt`. It does not execute setup
code, call pip, read installed distributions, resolve dependencies, fetch URLs or
evaluate environment markers. Runtime declarations come from `project.dependencies`;
dev includes those plus `project.optional-dependencies.dev`.

Results preserve raw declared requirements and normalized lock names, exact versions
and marker expressions. They describe checked-in metadata, not the active environment
or a proof that declared constraints and locks agree. Hashes cover the exact source
bytes. Direct URL requirements, editable installs, include/index directives, wildcard
or unpinned lock entries, duplicate normalized lock names and malformed TOML are
rejected as `invalid_metadata`, without echoing their contents. Dynamic dependencies
are unsupported. Comments and blank lock lines are ignored. The current unhashed
pip-compile lock format is supported; hash continuations are rejected explicitly.

Metadata shares the regular-file, link, size, identity and deadline checks used by
source reads, but only these three fixed metadata paths get a `.toml`/`.txt` exception.
`get_file` cannot use this exception. Limits are 200 declarations and 500 lock entries;
missing/unreadable files, oversized files, deadline expiry and result limits use the
existing error codes. No partial dependency inventory is returned.

## Run local stdio and packaged artifacts

From the checkout, configure an MCP client to launch `python -m app.mcp_server`.
After `python -m pip install .`, `consumer-mcp` works from any directory. The wheel
bundles a build-time snapshot of `app/*.py`, `pyproject.toml` and both lockfiles under
its own evidence directory. It never scans unrelated installed packages. Source paths
remain repository-relative; rebuild the artifact to refresh its snapshot.

The process waits for the client's initialization handshake. Standard output is
reserved for newline-delimited MCP messages; diagnostics use stderr. Never allocate
a TTY. Run the synthetic client to initialize, discover all tools, compare search
and file hashes, read both dependency groups, test rejected inputs and close stdin:

```sh
python scripts/smoke_consumer_mcp.py
python -m pytest tests/test_dependencies.py tests/test_mcp_transport.py -q
```

Container workflow:

```sh
docker compose build consumer-mcp
docker compose run --rm --no-deps -T consumer-mcp
# Or run a complete synthetic client against the built image:
docker build -t api-consumer-demo .
python scripts/smoke_consumer_mcp.py --image api-consumer-demo
```

For a stdio client use command `docker`, arguments
`compose run --rm --no-deps -T consumer-mcp`, and this checkout as its working directory.
Compose disables networking, publishes no ports, runs as UID 10001, drops capabilities,
uses a read-only filesystem and caps CPU, memory and process count. No credentials
or host directories are mounted. The image's default command remains the HTTP demo.

Cold initialization/request timeout in the smoke client is 30 seconds, overall session
60 seconds, with a 90-second CI process limit. EOF closes the server; the SDK owns
subprocess cleanup, and the Docker smoke client force-removes only its uniquely named
container in a finally block. Compose has a five-second stop grace period. Invalid
UTF-8 or frames over 16 KiB close stdio before parsing. Clients own idle-process
termination; the cooperative filesystem limits above still apply. Tests cover EOF,
invalid frames and malformed metadata. CI tests both the installed wheel outside the
checkout and the container with networking disabled before image publication.
