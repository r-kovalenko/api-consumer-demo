import json
from functools import partial
from pathlib import Path

import httpx
import pytest
from pydantic import ValidationError

from app.client import fetch_customer
from app.contact_preview import preview_default_contact
from app.migrated_v2 import (
    SummaryUnavailable,
    discover_capabilities,
    fetch_customer_summary_v2,
    fetch_customer_v2,
    fetch_preferences_v2,
    preview_contact_v2,
)
from app.preferences import fetch_preferences

DATA = json.loads(
    (Path(__file__).parent / "fixtures/provider-migration-cases.json").read_text(encoding="utf-8")
)
CASES = {case["id"]: case for case in DATA["cases"]}
MIGRATIONS = [
    ("customer-name-rename", fetch_customer, fetch_customer_v2, ValidationError),
    (
        "contact-channel-required",
        preview_default_contact,
        partial(preview_contact_v2, channel="email"),
        httpx.HTTPStatusError,
    ),
    ("preference-revision-type", fetch_preferences, fetch_preferences_v2, ValidationError),
]
READS = [
    partial(fetch_customer_v2, customer_id=1),
    partial(fetch_preferences_v2, customer_id=1),
    partial(preview_contact_v2, customer_id=1, channel="email"),
    discover_capabilities,
]


def mock_client(handler, version="v2"):
    return httpx.Client(
        base_url=f"https://provider.example/{version}/",
        transport=httpx.MockTransport(handler),
        follow_redirects=True,
    )


@pytest.mark.parametrize("case_id,old,new,failure", MIGRATIONS)
def test_matrix_preserves_v1_failure_and_explicit_v2_success(case_id, old, new, failure):
    case = CASES[case_id]
    requests = []

    def handle(request):
        requests.append(request)
        assert request.method.lower() == case["method"]
        assert request.extensions["timeout"]["read"] == 5
        examples = [e for e in case["examples"] if e["version"] == "v2"]
        example = next(
            e
            for e in examples
            if request.method != "POST" or e["body"] == json.loads(request.content)
        )
        assert request.url.path == example["url"]
        return httpx.Response(
            example["status"], json=example.get("response", {"detail": "Missing channel"})
        )

    with mock_client(handle) as client:
        with pytest.raises(failure):
            old(client, 1)
        result = new(client, 1)
    expected = next(
        e["response"] for e in case["examples"] if e["version"] == "v2" and e["status"] == 200
    )
    assert result.model_dump() == expected
    assert len(requests) == 2


def test_removed_summary_is_explicitly_unavailable_without_network():
    with mock_client(lambda request: pytest.fail("No replacement request is permitted")) as client:
        with pytest.raises(SummaryUnavailable, match="unavailable"):
            fetch_customer_summary_v2(client, 1)


@pytest.mark.parametrize("version", ["v1", "v2"])
def test_capabilities_discovery_is_optional(version):
    example = next(e for e in CASES["capabilities-addition"]["examples"] if e["version"] == version)

    def handle(request):
        assert request.url.path == example["url"]
        return httpx.Response(example["status"], json=example["response"])

    with mock_client(handle, version) as client:
        result = discover_capabilities(client)
    if version == "v1":
        assert result is None
    else:
        assert result.model_dump() == example["response"]


@pytest.mark.parametrize("call", READS)
@pytest.mark.parametrize("status", [401, 422, 503, 302])
def test_failures_never_fall_back_or_follow_redirects(call, status):
    requests = []

    def handle(request):
        requests.append(request)
        return httpx.Response(
            status,
            json={"detail": "Synthetic failure"},
            headers={"location": "https://other.example/"},
        )

    with mock_client(handle) as client:
        with pytest.raises(httpx.HTTPStatusError):
            call(client)
    assert len(requests) == 1


@pytest.mark.parametrize("call", READS)
def test_timeout_is_not_unsupported_or_retried(call):
    requests = []

    def handle(request):
        requests.append(request)
        raise httpx.ReadTimeout("Synthetic timeout", request=request)

    with mock_client(handle) as client:
        with pytest.raises(httpx.ReadTimeout):
            call(client)
    assert len(requests) == 1


@pytest.mark.parametrize(
    "call,payload",
    [
        (READS[0], {"id": 1, "name": "Demo Customer"}),
        (READS[1], {"revision": 1}),
        (READS[2], {"customer_id": 1, "channel": "email", "delivered": True}),
        (READS[3], {"channels": ["fax"]}),
    ],
)
def test_incompatible_shapes_are_not_coerced(call, payload):
    with mock_client(lambda request: httpx.Response(200, json=payload)) as client:
        with pytest.raises(ValidationError):
            call(client)


@pytest.mark.parametrize("channel", [None, "fax", 1])
def test_invalid_channel_rejected_before_request(channel):
    with mock_client(lambda request: pytest.fail("Invalid input must not send")) as client:
        with pytest.raises(ValidationError):
            preview_contact_v2(client, 1, channel=channel)


def test_channel_has_no_implicit_default():
    with mock_client(lambda request: pytest.fail("Missing channel must not send")) as client:
        with pytest.raises(TypeError):
            preview_contact_v2(client, 1)


@pytest.mark.parametrize(
    "call",
    [
        fetch_customer_v2,
        fetch_preferences_v2,
        partial(preview_contact_v2, channel="email"),
        fetch_customer_summary_v2,
    ],
)
def test_invalid_identifier_is_not_a_path(call):
    with mock_client(lambda request: pytest.fail("Invalid identifier must not send")) as client:
        with pytest.raises(ValueError):
            call(client, "../secret")


def test_sms_is_explicit_and_never_delivered():
    def handle(request):
        assert json.loads(request.content) == {"channel": "sms"}
        return httpx.Response(200, json={"customer_id": 1, "channel": "sms", "delivered": False})

    with mock_client(handle) as client:
        assert preview_contact_v2(client, 1, channel="sms").delivered is False
