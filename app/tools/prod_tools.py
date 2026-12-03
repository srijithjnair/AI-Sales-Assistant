#Contains product search and stock-check functions
import json
import re

from langchain_core.tools import tool
from app.data.data_access import get_products


@tool
def search_products(query: str) -> str:
    
    """Search active products and return up to three
    relevant catalogue matches."""

    stop_words = {
        "a", "an", "the", "for", "and", "or",
        "with", "i", "need", "want", "please",
        "looking", "recommend", "some",
    }

    terms = {
        term
        for term in re.findall(r"[a-z0-9]+", query.casefold())
        if term not in stop_words
    }

    if not terms:
        return json.dumps({"products": []}, indent=2)

    products = get_products()
    matches = []

    for product in products:

        if not product.get("is_active", True):
            continue

        searchable_text = " ".join(
            str(product.get(field, ""))
            for field in (
                "sku",
                "name",
                "category",
                "description",
            )
        ).casefold()

        matched_terms = sum(
            term in searchable_text
            for term in terms
        )

        if matched_terms:
            matches.append(
                (
                    matched_terms,
                    {
                        "sku": product.get("sku"),
                        "name": product.get("name"),
                        "category": product.get("category"),
                        "description": product.get("description"),
                        "price": product.get("price"),
                    },
                )
            )

    # Highest keyword overlap first.
    matches.sort(
        key=lambda item: item[0],
        reverse=True,
    )

    return json.dumps(
        {
            "products": [
                product
                for _, product in matches[:3]
            ]
        },
        indent=2,
    )

@tool
def check_product_stock(sku: str) -> str:
    """Check current stock using an exact product SKU."""

    normalized_sku = sku.strip().casefold()

    for product in get_products():
        if product["sku"].casefold() != normalized_sku:
            continue

        if not product.get("is_active", True):
            return json.dumps({
                "found": False,
                "sku": sku.strip().upper(),
                "reason": "Product is inactive.",
            })

        return json.dumps({
            "found": True,
            "sku": product["sku"],
            "product_name": product["name"],
            "stock_quantity": product["stock_quantity"],
            "in_stock": product["stock_quantity"] > 0,
        })

    return json.dumps({
        "found": False,
        "sku": sku.strip().upper(),
        "reason": "Product was not found.",
    })