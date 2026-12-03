
from decimal import Decimal

from fastapi import APIRouter, Request
from pydantic import BaseModel, Field

router = APIRouter(
    prefix="/delivery",
    tags=["Delivery"],
)

class DeliveryEstimateRequest(BaseModel):
    destination_city: str = Field(min_length=2)

class DeliveryEstimateResponse(BaseModel):
    destination_city: str
    estimated_delivery_days: int
    delivery_charge: Decimal
    currency: str = "INR"
    is_mock_estimate: bool = True


@router.post("/estimate", response_model=DeliveryEstimateResponse)
def estimate_delivery(request: DeliveryEstimateRequest):

    # Mock response: no real courier API is connected.
    return DeliveryEstimateResponse(
        destination_city=request.destination_city,
        estimated_delivery_days=5,
        delivery_charge=Decimal("500.00"),
    )


@router.get("/utcp")
def delivery_utcp_manual(request: Request):

    base_url = str(request.base_url).rstrip("/")

    return {
        "manual_version": "1.0.0",
        "utcp_version": "1.0.2",
        "tools": [
            {
                "name": "estimate_delivery",
                "description": (
                    "Get estimated delivery time and charge "
                    "for a destination city."
                ),
                "tags": ["delivery", "quotation"],
               "inputs": {
                    "type": "object",
                    "properties": {
                        "body": {
                            "type": "object",
                            "properties": {
                                "destination_city": {
                                    "type": "string",
                                    "description": "Delivery destination city",
                                }
                            },
                            "required": ["destination_city"],
                        }
                    },
                    "required": ["body"],
                },
                "outputs": {
                    "type": "object",
                    "properties": {
                        "destination_city": {"type": "string"},
                        "estimated_delivery_days": {"type": "integer"},
                        "delivery_charge": {"type": "string"},
                        "currency": {"type": "string"},
                        "is_mock_estimate": {"type": "boolean"},
                    },
                },
                "tool_call_template": {
                    "call_template_type": "http",
                    "url": f"{base_url}/delivery/estimate",
                    "http_method": "POST",
                    "content_type": "application/json",
                    "body_field": "body",
                },
            }
        ],
    }
