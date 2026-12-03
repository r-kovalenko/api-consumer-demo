# Opt-in v2 consumer examples

The functions in `app/migrated_v2.py` are explicit alternatives to the v1 call sites.
Importing them does not replace the old client, change application configuration,
retry failed requests or perform any migration automatically. The original v1 tests
continue to demonstrate intentional incompatibility against v2.

## Compatibility matrix

| Provider scenario | Original v1 call against v2 | Explicit v2 adaptation | Expected result |
| --- | --- | --- | --- |
| `customer-name-rename` | `fetch_customer` rejects missing `name` | `fetch_customer_v2` requires `full_name` | `CustomerV2(id=1, full_name="Demo Customer")` |
| `customer-summary-removal` | `fetch_customer_summary` raises HTTP 404 | `fetch_customer_summary_v2` disables this feature locally | `SummaryUnavailable`; no request or replacement summary |
| `contact-channel-required` | `preview_default_contact` sends `{}` and receives 422 | `preview_contact_v2(..., channel="email")` | Typed preview with explicit channel and `delivered=False` |
| `preference-revision-type` | `fetch_preferences` rejects string revision | `fetch_preferences_v2` requires a string | Preserve `"rev-1"` exactly; no numeric conversion |
| `capabilities-addition` | No affected v1 call site | `discover_capabilities` | v2 channels; `None` only for HTTP 404 on a server without discovery |

Summary removal cannot be turned into migrated request success: the provider has
no replacement. The consumer must show the feature as unavailable or retain v1 for
that capability. It must not fabricate a summary from the customer's name.

## Explicit usage

For a deliberately started local synthetic provider:

```python
import httpx
from app.migrated_v2 import (
    SummaryUnavailable,
    discover_capabilities,
    fetch_customer_summary_v2,
    fetch_customer_v2,
    fetch_preferences_v2,
    preview_contact_v2,
)

with httpx.Client(base_url="http://localhost:8000/v2/") as client:
    customer = fetch_customer_v2(client, 1)
    display_name = customer.full_name
    revision_token = fetch_preferences_v2(client, 1).revision
    preview = preview_contact_v2(client, 1, channel="email")
    capabilities = discover_capabilities(client)
    try:
        fetch_customer_summary_v2(client, 1)
    except SummaryUnavailable:
        summary_status = "Unavailable in API v2"
```

Choose the version and destination in trusted caller configuration. No arbitrary
URL input is exposed through the demo's health-only HTTP API. Keep the trailing
slash on the base URL. Do not pass real credentials or data to these examples.

`channel` is a required keyword argument with no default; invalid values fail
validation before HTTP. Only `email` and `sms` are accepted. Contact previews never
deliver messages; a response claiming delivery fails validation. The revision is
an opaque string: do not strip prefixes, increment it or infer ordering semantics.

## Failures and offline validation

All requests use explicit five-second HTTPX timeouts and disable redirects, even
when the injected client enables them. HTTP failures, timeout errors, malformed
JSON and schema violations propagate to the caller without retries or v1 fallback.
Optional discovery returns `None` only for 404; 401, 422, 503, timeouts and malformed
payloads remain failures. Positive integer customer identifiers are checked before
network access. Applications should translate exceptions to safe UI errors rather
than logging raw HTTP content or client configuration.

```sh
python -m pytest tests/test_migrated_v2.py -v
python -m pytest --cov=app
```

Tests use `httpx.MockTransport` and the same checksummed
[provider fixtures](../tests/fixtures/provider-migration-cases.json) as the v1 suite.
No live service, token, paid API or mutable remote fetch is needed. See the pinned
[provider migration guide](https://github.com/r-kovalenko/api-provider-demo/blob/9be368e44ba5eaf8e02adb42c7f94268118a21d4/docs/migration-v2.md)
for stable scenario anchors and the authoritative before/after examples.

This checkpoint is based on consumer PR #39 and provider PRs #23/#24, which are
unmerged prerequisites. Revalidate the fixture snapshot after their merges. These
are bounded synthetic integration examples, not a general untrusted-response
fetcher, production resilience layer, or MCP implementation.
