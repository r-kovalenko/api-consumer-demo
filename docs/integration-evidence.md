# Searchable v1 integration evidence

These are deliberate v1 call sites, not migrated clients. Inject an `httpx.Client`
whose trusted base URL ends in `/v1/`. Selecting `/v2/` exposes the incompatibilities
below. No endpoint accepts an untrusted base URL; configuring destinations belongs
to the trusted caller. The app's HTTP surface remains its health endpoint.

| Provider scenario | Source file / named function | v1 outcome | Same call against v2 |
| --- | --- | --- | --- |
| `customer-name-rename` | `app/client.py` / `fetch_customer` | Parse required `name` | Pydantic ValidationError: `name` missing |
| `customer-summary-removal` | `app/customer_summary.py` / `fetch_customer_summary` | Parse customer summary | HTTPStatusError: 404; no replacement fabricated |
| `contact-channel-required` | `app/contact_preview.py` / `preview_default_contact` | POST `{}` uses email default; delivered is false | HTTPStatusError: 422; channel not supplied |
| `preference-revision-type` | `app/preferences.py` / `fetch_preferences` | Parse integer revision | ValidationError for string `rev-1` |

The compatible `capabilities-addition` has no affected v1 call site. Its example is
retained in the provider fixture snapshot for the later migration task; absence of
a v1 consumer call is not an evidence gap about a breaking change.

## Locate evidence

Run from this checkout:

```sh
rg -n 'name|customers/|summary|contact-preview|revision' app
```

Use the returned current file/line numbers as exact-search evidence. The named
functions and scenario IDs are stable anchors; line numbers may change with code.
Do not reuse line numbers from another revision or infer impact from filenames alone.

## Reproduce without network

```sh
python -m pytest tests/test_evidence_integrations.py -v
python -m pytest --cov=app
```

Tests run the actual client functions through `httpx.MockTransport` against the
[copied provider cases](../tests/fixtures/provider-migration-cases.json). Their
[provenance](../tests/fixtures/provenance.json) records the exact provider commit,
source URL and canonical JSON SHA-256 (independent of checkout line endings).
The snapshot was revalidated against merged provider revision
`f208832582e6ecb74fdfe7cf3410bec3e22cfb2c` on 2026-12-08; its canonical content is
unchanged. CI never fetches mutable provider main or requires a running provider.

The tests assert exact method/path/body, valid v1 results, deliberate v2 failures,
malformed JSON/schema, 404/422/503, redirects and timeouts. Positive integer IDs are
validated before any request, redirects are disabled even on a redirect-enabled
client, and each request uses a five-second HTTPX timeout. No automatic retry or
silent v2 fallback occurs. Exceptions propagate to the caller; don't expose their
raw HTTP content or configuration in a public API or logs.

This small demo client assumes bounded synthetic provider responses. It is not a
general-purpose untrusted URL fetcher or production resilience layer. It does not
send real contact messages or perform migrations. Read-only [MCP evidence](consumer-mcp.md)
now exposes source search/file operations through the SDK. Separate
[explicit v2 adaptations](migration-v2.md) retain these v1 incompatibility fixtures.
