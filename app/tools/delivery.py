import json
import os
from decimal import Decimal, InvalidOperation

from utcp.utcp_client import UtcpClient

async def get_delivery_estimate(destination_city: str) -> dict:

    if not destination_city or not destination_city.strip():
        raise ValueError("Destination city is required.")

    base_url = os.getenv(
        "DELIVERY_API_BASE_URL",
        "http://127.0.0.1:8000",
    ).rstrip("/")

    # Register the delivery service's UTCP manual.
    client = await UtcpClient.create(
        config={
            "manual_call_templates": [
                {
                    "name": "brightbench_delivery",
                    "call_template_type": "http",
                    "url": f"{base_url}/delivery/utcp",
                    "http_method": "GET",
                }
            ]
        }
    )

    try:
        # UTCP discovers the tool from the manual and invokes it.
        result = await client.call_tool(
            tool_name="brightbench_delivery.estimate_delivery",
            tool_args={
                "body": {
                    "destination_city": destination_city,
                }
            },
        )

    finally:
        await client.close()

    # Normalize the UTCP result.
    if hasattr(result, "model_dump"):
        result = result.model_dump()

    if isinstance(result, str):
        try:
            result = json.loads(result)
        except json.JSONDecodeError as exc:
            raise ValueError("Delivery service returned invalid JSON.") from exc

    if not isinstance(result, dict):
        raise ValueError("Delivery service returned an invalid response.")

    # Validate the fields required by the delivery tool contract.
    required = {
        "destination_city",
        "estimated_delivery_days",
        "delivery_charge",
        "currency",
        "is_mock_estimate",
    }

    if not required.issubset(result):
        raise ValueError("Delivery response is missing required fields.")

    if result["destination_city"].strip().casefold() != destination_city.strip().casefold():
        raise ValueError("Delivery service returned an estimate for a different city.")

    days = result["estimated_delivery_days"]

    if not isinstance(days, int) or isinstance(days, bool) or days < 1:
        raise ValueError("Invalid estimated delivery days.")

    try:
        charge = Decimal(str(result["delivery_charge"]))
    except (InvalidOperation, ValueError) as exc:
        raise ValueError("Invalid delivery charge.") from exc

    if not charge.is_finite() or charge < 0:
        raise ValueError("Delivery charge must be a non-negative amount.")

    if result["currency"] != "INR":
        raise ValueError("Delivery service returned an unsupported currency.")

    if not isinstance(result["is_mock_estimate"], bool):
        raise ValueError("Invalid delivery estimate type.")

    result["delivery_charge"] = str(charge)
    return result