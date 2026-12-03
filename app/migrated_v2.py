"""Explicit opt-in v2 examples; v1 integrations remain deliberately incompatible."""

from typing import Literal

import httpx
from pydantic import BaseModel, ConfigDict

from app.client import validate_customer_id
from app.contact_preview import ContactPreview


class CustomerV2(BaseModel):
    model_config = ConfigDict(strict=True)
    id: int
    full_name: str


class PreferencesV2(BaseModel):
    model_config = ConfigDict(strict=True)
    revision: str


class Capabilities(BaseModel):
    model_config = ConfigDict(strict=True)
    channels: list[Literal["email", "sms"]]


class ContactRequest(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")
    channel: Literal["email", "sms"]


class SummaryUnavailable(RuntimeError):
    """The v2 contract removed this capability without a replacement."""


def fetch_customer_v2(client: httpx.Client, customer_id: int) -> CustomerV2:
    validate_customer_id(customer_id)
    response = client.get(f"customers/{customer_id}", timeout=5, follow_redirects=False)
    response.raise_for_status()
    return CustomerV2.model_validate(response.json())


def preview_contact_v2(
    client: httpx.Client, customer_id: int, *, channel: Literal["email", "sms"]
) -> ContactPreview:
    validate_customer_id(customer_id)
    request = ContactRequest(channel=channel)
    response = client.post(
        f"customers/{customer_id}/contact-preview",
        json=request.model_dump(),
        timeout=5,
        follow_redirects=False,
    )
    response.raise_for_status()
    return ContactPreview.model_validate(response.json())


def fetch_preferences_v2(client: httpx.Client, customer_id: int) -> PreferencesV2:
    validate_customer_id(customer_id)
    response = client.get(f"customers/{customer_id}/preferences", timeout=5, follow_redirects=False)
    response.raise_for_status()
    return PreferencesV2.model_validate(response.json())


def discover_capabilities(client: httpx.Client) -> Capabilities | None:
    """Optional discovery: only HTTP 404 means unsupported; other failures propagate."""
    response = client.get("capabilities", timeout=5, follow_redirects=False)
    if response.status_code == 404:
        return None
    response.raise_for_status()
    return Capabilities.model_validate(response.json())


def fetch_customer_summary_v2(client: httpx.Client, customer_id: int) -> None:
    """Never send a request to the removed route or invent a substitute summary."""
    validate_customer_id(customer_id)
    raise SummaryUnavailable("Customer summaries are unavailable in API v2")
