from typing import Literal

import httpx
from pydantic import BaseModel, ConfigDict

from app.client import validate_customer_id


class ContactPreview(BaseModel):
    model_config = ConfigDict(strict=True)
    customer_id: int
    channel: Literal["email", "sms"]
    delivered: Literal[False]


def preview_default_contact(client: httpx.Client, customer_id: int) -> ContactPreview:
    """Deliberately rely on v1's default channel; v2 rejects this exact request."""
    validate_customer_id(customer_id)
    response = client.post(
        f"customers/{customer_id}/contact-preview", json={}, timeout=5, follow_redirects=False
    )
    response.raise_for_status()
    return ContactPreview.model_validate(response.json())
