import httpx
from pydantic import BaseModel, ConfigDict

from app.client import validate_customer_id


class CustomerSummary(BaseModel):
    model_config = ConfigDict(strict=True)
    customer_id: int
    summary: str


def fetch_customer_summary(client: httpx.Client, customer_id: int) -> CustomerSummary:
    """V1 summary call site; the removed v2 endpoint must remain an HTTP failure."""
    validate_customer_id(customer_id)
    response = client.get(f"customers/{customer_id}/summary", timeout=5, follow_redirects=False)
    response.raise_for_status()
    return CustomerSummary.model_validate(response.json())
