from datetime import date, timedelta
from decimal import Decimal, ROUND_HALF_UP

from app.data.data_access import get_products
from app.tools.delivery import get_delivery_estimate
from app.schemas.quotations import (
    QuotationRequest,
    QuotationLineItem,
    QuotationResponse,
)


TAX_PERCENT = Decimal("18")
VALIDITY_DAYS = 30
CENT = Decimal("0.01")


def money(value: Decimal) -> Decimal:
    return value.quantize(CENT, rounding=ROUND_HALF_UP)


def calculate_quote(request: QuotationRequest) -> dict:
    """Calculate product prices, discount and tax using the catalogue."""

    catalogue = {
        product["sku"].strip().upper(): product
        for product in get_products()
        if product.get("is_active", True)
    }

    items = []
    subtotal = Decimal("0")
    seen_skus = set()

    for requested_item in request.items:
        sku = requested_item.sku.strip().upper()

        if sku in seen_skus:
            raise ValueError(f"Duplicate product SKU: {sku}")
        seen_skus.add(sku)

        product = catalogue.get(sku)
        if product is None:
            raise ValueError(f"Product {sku} does not exist or is inactive.")

        available_stock = int(product.get("stock_quantity", 0))
        if requested_item.quantity > available_stock:
            raise ValueError(
                f"Insufficient stock for {sku}. "
                f"Available: {available_stock}, "
                f"requested: {requested_item.quantity}."
            )

        unit_price = Decimal(str(product["price"]))
        line_total = money(unit_price * requested_item.quantity)
        subtotal += line_total

        items.append(
            QuotationLineItem(
                sku=sku,
                product_name=product["name"],
                quantity=requested_item.quantity,
                unit_price=money(unit_price),
                line_total=line_total,
            )
        )

    subtotal = money(subtotal)

    discount_amount = money(
        subtotal * request.discount_percent / Decimal("100")
    )
    
    taxable_amount = money(subtotal - discount_amount)
    tax_amount = money(
        taxable_amount * TAX_PERCENT / Decimal("100")
    )

    return {
        "items": items,
        "subtotal": subtotal,
        "discount_percent": request.discount_percent,
        "discount_amount": discount_amount,
        "taxable_amount": taxable_amount,
        "tax_percent": TAX_PERCENT,
        "tax_amount": tax_amount,
        "total_before_delivery": money(taxable_amount + tax_amount),
    }


async def create_quotation(
    request: QuotationRequest,
    *,
    workflow_thread_id: str,
) -> QuotationResponse:

    if not workflow_thread_id:
        raise ValueError("Workflow thread ID is required.")

    calculation = calculate_quote(request)

    # Delivery estimation is provided by the UTCP service.
    delivery = await get_delivery_estimate(request.destination_city)
   
    delivery_charge = money(Decimal(str(delivery["delivery_charge"])))

    return QuotationResponse(
        quote_reference=workflow_thread_id,
        customer_name=request.customer_name,
        company=request.company,
        validity_date=date.today() + timedelta(days=VALIDITY_DAYS),
        items=calculation["items"],
        subtotal=calculation["subtotal"],
        discount_percent=calculation["discount_percent"],
        discount_amount=calculation["discount_amount"],
        taxable_amount=calculation["taxable_amount"],
        tax_percent=calculation["tax_percent"],
        tax_amount=calculation["tax_amount"],
        delivery_charge=delivery_charge,
        estimated_delivery_days=delivery["estimated_delivery_days"],
        grand_total=money(
            calculation["total_before_delivery"] + delivery_charge
        ),
    )