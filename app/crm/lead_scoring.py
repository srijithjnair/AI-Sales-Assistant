from decimal import Decimal


def calculate_requested_quantity(enquiry: dict) -> int:

    return sum(
        int(item["quantity"])
        for item in enquiry.get("requested_items", [])
        if item.get("quantity") is not None
    )


def calculate_lead_score(
    quotation: dict,
    enquiry: dict,
) -> int:

    score = 0

    # 1. Quotation value.
    total = Decimal(
        str(quotation["grand_total"])
    )

    if total >= Decimal("50000"):
        score += 40

    elif total >= Decimal("25000"):
        score += 30

    else:
        score += 20

    # 2. Requested quantity across all quotation items.
    quantity = sum(
        int(item["quantity"])
        for item in quotation["items"]
    )

    if quantity >= 5:
        score += 20

    # 3. Customer requirements.
    if enquiry.get("requirements"):
        score += 20

    # 4. Customer-stated budget.
    if enquiry.get("budget"):
        score += 20

    return min(score, 100)

