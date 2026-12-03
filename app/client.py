import httpx
from pydantic import BaseModel


class Customer(BaseModel):
    id: int
    name: str


def fetch_customer(client: httpx.Client, customer_id: int) -> Customer:
    """Consume v1; a v2 response should fail validation until migrated."""
    validate_customer_id(customer_id)
    response = client.get(f"customers/{customer_id}", timeout=5, follow_redirects=False)
    response.raise_for_status()
    return Customer.model_validate(response.json())


def validate_customer_id(customer_id: int) -> None:
    """Keep identifiers as data rather than caller-controlled URL paths."""
    if type(customer_id) is not int or customer_id < 1:
        raise ValueError("customer_id must be a positive integer")
