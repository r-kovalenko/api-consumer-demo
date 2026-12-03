import httpx
from pydantic import BaseModel, ConfigDict

from app.client import validate_customer_id


class Preferences(BaseModel):
    model_config = ConfigDict(strict=True)
    revision: int


def fetch_preferences(client: httpx.Client, customer_id: int) -> Preferences:
    """V1 numeric revision consumer; never coerce the v2 opaque string."""
    validate_customer_id(customer_id)
    response = client.get(f"customers/{customer_id}/preferences", timeout=5, follow_redirects=False)
    response.raise_for_status()
    return Preferences.model_validate(response.json())
