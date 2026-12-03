import hashlib
import inspect
import json
from pathlib import Path

import httpx
import pytest
from pydantic import ValidationError

from app.client import fetch_customer
from app.contact_preview import preview_default_contact
from app.customer_summary import fetch_customer_summary
from app.preferences import fetch_preferences

ROOT = Path(__file__).resolve().parents[1]
FIXTURES = Path(__file__).parent / "fixtures"
PROVIDER = json.loads((FIXTURES / "provider-migration-cases.json").read_text(encoding="utf-8"))
CASES = {case["id"]: case for case in PROVIDER["cases"]}
CALLS = {
    "customer-name-rename": (fetch_customer, ValidationError),
    "customer-summary-removal": (fetch_customer_summary, httpx.HTTPStatusError),
    "contact-channel-required": (preview_default_contact, httpx.HTTPStatusError),
    "preference-revision-type": (fetch_preferences, ValidationError),
}


def test_pinned_fixture_provenance_and_searchable_call_sites():
    provenance = json.loads((FIXTURES / "provenance.json").read_text(encoding="utf-8"))
    canonical = json.dumps(PROVIDER, sort_keys=True, separators=(",", ":")).encode()
    assert hashlib.sha256(canonical).hexdigest() == provenance["canonical_sha256"]
    assert len(provenance["provider_commit"]) == 40
    assert provenance["source"].endswith(
        f"/{provenance['provider_commit']}/docs/migration-cases.json"
    )
    assert set(CALLS) == {c["id"] for c in PROVIDER["cases"] if c["compatibility"] == "breaking"}
    guide = (ROOT / "docs/integration-evidence.md").read_text(encoding="utf-8")
    for case_id, (call, _) in CALLS.items():
        source = Path(inspect.getsourcefile(call)).relative_to(ROOT).as_posix()
        assert source in guide and call.__name__ in guide and case_id in guide
        assert inspect.getsourcelines(call)[1] > 0


@pytest.mark.parametrize("case_id", CALLS)
@pytest.mark.parametrize("version", ["v1", "v2"])
def test_real_v1_calls_against_pinned_versioned_examples(case_id, version):
    case = CASES[case_id]
    example = next(e for e in case["examples"] if e["version"] == version)
    calls = []

    def handler(request):
        calls.append(request)
        assert request.method.lower() == case["method"]
        assert request.url.path == example["url"]
        assert request.extensions["timeout"]["read"] == 5
        if "body" in example:
            assert json.loads(request.content) == example["body"]
        payload = example.get("response", {"detail": [{"loc": example.get("error_location")}]})
        return httpx.Response(example["status"], json=payload)

    call, failure = CALLS[case_id]
    with httpx.Client(
        base_url=f"https://provider.example/{version}/", transport=httpx.MockTransport(handler)
    ) as client:
        if version == "v1":
            assert call(client, 1).model_dump() == example["response"]
        else:
            with pytest.raises(failure):
                call(client, 1)
    assert len(calls) == 1  # No silent retries or fallback adaptations.


@pytest.mark.parametrize("call,_", CALLS.values(), ids=CALLS)
@pytest.mark.parametrize("status", [404, 422, 503, 302])
def test_http_failures_and_redirects_are_not_success(call, _, status):
    requests = []

    def handler(request):
        requests.append(request)
        return httpx.Response(
            status,
            json={"detail": "Synthetic failure"},
            headers={"location": "https://other.example/"},
        )

    with httpx.Client(
        base_url="https://provider.example/v1/",
        follow_redirects=True,
        transport=httpx.MockTransport(handler),
    ) as client:
        with pytest.raises(httpx.HTTPStatusError):
            call(client, 1)
    assert len(requests) == 1


@pytest.mark.parametrize("call,_", CALLS.values(), ids=CALLS)
def test_timeouts_propagate_without_retry(call, _):
    requests = []

    def handler(request):
        requests.append(request)
        raise httpx.ReadTimeout("Synthetic timeout", request=request)

    with httpx.Client(
        base_url="https://provider.example/v1/", transport=httpx.MockTransport(handler)
    ) as client:
        with pytest.raises(httpx.ReadTimeout):
            call(client, 1)
    assert len(requests) == 1


@pytest.mark.parametrize("call,_", CALLS.values(), ids=CALLS)
@pytest.mark.parametrize("content,error", [(b"{}", ValidationError), (b"not-json", ValueError)])
def test_schema_and_json_errors_remain_explicit(call, _, content, error):
    with httpx.Client(
        base_url="https://provider.example/v1/",
        transport=httpx.MockTransport(lambda request: httpx.Response(200, content=content)),
    ) as client:
        with pytest.raises(error):
            call(client, 1)


@pytest.mark.parametrize("call,_", CALLS.values(), ids=CALLS)
@pytest.mark.parametrize("identifier", ["../secret", "https://other.example", True, 0, -1])
def test_identifiers_cannot_change_request_paths(call, _, identifier):
    def unexpected(request):
        pytest.fail("Invalid identifiers must fail before sending a request")

    with httpx.Client(
        base_url="https://provider.example/v1/", transport=httpx.MockTransport(unexpected)
    ) as client:
        with pytest.raises(ValueError, match="positive integer"):
            call(client, identifier)
