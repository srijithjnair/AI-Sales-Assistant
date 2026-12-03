from typing import Literal

from pydantic import BaseModel, EmailStr, Field


EnquiryIntent = Literal[
    "product_inquiry",
    "quotation_request",
    "other",
]

class RequestedItem(BaseModel):

    product_query: str = Field(
        ...,
        min_length=2,
        description=(
            "Requested product name or description. "
            "If only an SKU is supplied, use that SKU here too."
        ),
    )

    sku: str | None = Field(
        ...,
        description=(
            "Exact product SKU if explicitly provided; "
            "otherwise null."
        ),
    )

    quantity: int | None = Field(
        ...,
        ge=1,
        description=(
            "Quantity requested for this specific product; "
            "otherwise null."
        ),
    )


class EnquiryExtraction(BaseModel):

    intent: EnquiryIntent = Field(
        ...,
        description="The primary intent of the customer's message.",
    )

    requested_items: list[RequestedItem] = Field(
        ...,
        description=(
            "One entry for each distinct requested product. "
            "Use an empty list if no product is specified."
        ),
    )

    budget: str | None = Field(
        ...,
        description=(
            "Explicitly stated budget, preserving currency "
            "and wording; otherwise null."
        ),
    )

    requirements: list[str] = Field(
        ...,
        description=(
            "Explicit product requirements. "
            "Return an empty list if none."
        ),
    )

    summary: str = Field(
        ...,
        description="A concise summary of the enquiry.",
    )

    destination_city: str | None = Field(
        ...,
        description=(
            "Delivery destination city. Extract it when the customer "
            "explicitly specifies a delivery location. Also use the "
            "city of a named office, site or project when the customer "
            "requests products to furnish or equip that location, "
            "unless a different delivery city is specified. "
            "Do not use unrelated headquarters or billing locations. "
            "Return null when the destination cannot be determined."
        ),
    )


class EnquiryResult(EnquiryExtraction):
    missing_information: list[str]