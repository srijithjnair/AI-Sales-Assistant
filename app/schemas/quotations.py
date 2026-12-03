
from decimal import Decimal
from datetime import date
from pydantic import BaseModel, Field

# QUOTATION INPUT
class QuotationItemInput(BaseModel):
    sku: str = Field(min_length=2)
    quantity: int = Field(ge=1)


class QuotationRequest(BaseModel):
    customer_name: str = Field(min_length=2)
    company: str | None = None
    destination_city: str = Field(min_length=2)

    items: list[QuotationItemInput] = Field(
        min_length=1,
        max_length=3,
    )

    discount_percent: Decimal = Field(
        default=Decimal("0"),
        ge=0,
        le=100,
    )

# QUOTATION OUTPUT
class QuotationLineItem(BaseModel):
    sku: str
    product_name: str
    quantity: int
    unit_price: Decimal
    line_total: Decimal


class QuotationResponse(BaseModel):
    quote_reference: str
    customer_name: str
    company: str | None
    validity_date: date

    items: list[QuotationLineItem]

    subtotal: Decimal
    discount_percent: Decimal
    discount_amount: Decimal

    taxable_amount: Decimal
    tax_percent: Decimal
    tax_amount: Decimal

    delivery_charge: Decimal
    estimated_delivery_days: int

    grand_total: Decimal
    currency: str = "INR"
