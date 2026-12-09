# api-consumer-demo

Typed v1 customer, summary, contact-preview and preferences clients. Tests demonstrate
v1 success and explicit failures for the v2 rename, removed endpoint, required channel
and revision type change. Separate [opt-in v2 examples](docs/migration-v2.md) demonstrate
the explicit adaptations while preserving those failures. Read-only [consumer MCP
source evidence](docs/consumer-mcp.md) provides bounded exact search and file reads
and declared/locked dependency metadata through a runnable local stdio server.
The wheel includes a bounded source snapshot; Docker Compose runs the MCP service
without networking or host mounts. See the linked guide for startup and smoke tests.

Part of [API Contract Copilot](https://github.com/r-kovalenko/api-contract-copilot). Features and tasks are tracked in the shared GitHub Project and this repository's issues.

## Run and test

Requires Python 3.12.

```sh
python -m venv .venv
# Windows: .venv\Scripts\Activate.ps1
# macOS/Linux: source .venv/bin/activate
python -m pip install -r requirements-dev.txt
python -m ruff check .
python -m ruff format --check .
python -m pytest --cov=app
python -m uvicorn app.main:app --reload
```

The health endpoint is `/health`.

The integration entry point is `app/client.py`. Inject an `httpx.Client` configured with the provider base URL. Tests use an in-memory mock transport, so no network or running provider is required.

See [integration evidence](docs/integration-evidence.md) for all named call sites,
the compatibility matrix, pinned provider examples, failure handling and exact-search
commands. The fixture snapshot is revalidated against merged provider revision
`f208832582e6ecb74fdfe7cf3410bec3e22cfb2c`; its canonical content is unchanged.

## CI and delivery

Pull requests run lint, formatting, pytest with coverage, and container build/smoke tests. Successful main-branch builds publish `ghcr.io/r-kovalenko/api-consumer-demo:<commit-sha>`. No server deployment or paid model calls are configured. See [delivery details](https://github.com/r-kovalenko/api-contract-copilot/blob/main/docs/ci-cd.md).

Build locally: `docker build -t api-consumer-demo .`, then `docker run --rm -p 8000:8000 api-consumer-demo`.

Public visibility does not grant an open-source license; owner selection is pending.

## Coding and security

Project skills are in `.agents/skills/`; repository guidance is in [AGENTS.md](AGENTS.md). Follow the [OWASP control baseline](docs/security.md) and [GitHub environment-secret guide](docs/secrets.md). Required CI includes Gitleaks, Bandit, dependency audits, and CodeQL analysis before image publication.
