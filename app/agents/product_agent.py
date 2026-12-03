
import json
import re

from langchain_core.messages import (
    SystemMessage,
    HumanMessage,
    ToolMessage,
)

from app.llm import llm
from app.rag.doc_search import search_company_documents
from app.tools.prod_tools import search_products, check_product_stock


TOOLS = [search_products, check_product_stock]

TOOL_MAP = {
    tool.name: tool
    for tool in TOOLS
}

llm_with_tools = llm.bind_tools(TOOLS)

MAX_TOOL_ITERATIONS = 5

STOCK_PATTERN = re.compile(
    r"\b(stock|inventory|availability|available|in stock)\b",
    re.IGNORECASE,
)


SYSTEM_PROMPT = """
You are the Product Agent for BrightBench Office Solutions.

Your responsibilities:
1. Recommend suitable products from the catalogue.
2. Answer product and company-policy questions using retrieved
   company documents.
3. Verify stock when availability or requested quantities matter.

RULES:

PRODUCTS:
- Use search_products for catalogue information.
- Recommend no more than three products.
- Use actual catalogue names, SKUs and prices.
- Do not invent product information.

STOCK:
- Use check_product_stock for inventory information.
- Search the catalogue first unless an exact SKU is provided.
- Never assume a product is available without checking stock.
- When a requested quantity is provided, verify that quantity.

COMPANY DOCUMENTS:
- Use retrieved documents for company policies and information.
- Identify the source documents used.
- If the documents do not contain the answer, say so.
- Never invent company policies.

IMPORTANT:
- Do not calculate formal quotations, discounts, taxes or delivery.
- These responsibilities belong to the Quotation Agent.
- Never invent missing information.
"""


def apply_requested_quantity(
    stock: dict,
    requested_quantity: int | None,
) -> dict:

    stock = dict(stock)

    if (
        requested_quantity is None
        or stock.get("found") is False
    ):
        return stock

    available = stock.get("stock_quantity")

    if available is None:
        return stock

    available = int(available)

    stock.update({
        "requested_quantity": requested_quantity,
        "quantity_sufficient": (
            available >= requested_quantity
        ),
        "shortfall": max(
            0,
            requested_quantity - available,
        ),
    })

    return stock


def run_product_agent(
    question: str,
    documents: list[dict],
    requested_quantity: int | None = None,
    requested_sku: str | None = None,
) -> dict:

    document_context = "\n\n".join(
        f"Source: {doc['source']}\n{doc['content']}"
        for doc in documents
    )

    messages = [
        SystemMessage(content=SYSTEM_PROMPT),
        HumanMessage(
            content=(
                f"Customer question:\n{question}\n\n"
                f"Company documents:\n{document_context}"
            )
        ),
    ]

    products = []
    stock_checks = {}

    stock_required = (
        requested_quantity is not None
        or bool(STOCK_PATTERN.search(question))
    )

    # LLM tool-calling loop.
    for _ in range(MAX_TOOL_ITERATIONS):

        response = llm_with_tools.invoke(messages)
        messages.append(response)

        if not response.tool_calls:
            answer = str(response.content)
            break

        for call in response.tool_calls:

            tool_name = call["name"]
            arguments = call["args"]

            tool = TOOL_MAP.get(tool_name)

            if tool is None:
                raise RuntimeError(
                    f"Unknown Product Agent tool: {tool_name}"
                )

            raw_result = tool.invoke(arguments)

            result = (
                json.loads(raw_result)
                if isinstance(raw_result, str)
                else raw_result
            )

            if tool_name == "search_products":
                products = result.get("products", [])

            elif tool_name == "check_product_stock":

                sku = arguments["sku"].strip().upper()

                result = apply_requested_quantity(
                    result,
                    requested_quantity,
                )

                stock_checks[sku] = result

            messages.append(
                ToolMessage(
                    content=json.dumps(result),
                    tool_call_id=call["id"],
                    name=tool_name,
                )
            )

    else:
        raise RuntimeError(
            "Product Agent exceeded its tool-calling limit."
        )


    if requested_sku:

        sku_key = requested_sku.strip().upper()

        exact_match = next(
            (
                product
                for product in products
                if product.get("sku", "").strip().upper()
                == sku_key
            ),
            None,
        )

        if exact_match is None:

            raw_result = search_products.invoke({
                "query": requested_sku
            })

            catalogue_result = (
                json.loads(raw_result)
                if isinstance(raw_result, str)
                else raw_result
            )

            products = [
                product
                for product in catalogue_result.get("products", [])
                if product.get("sku", "").strip().upper()
                == sku_key
            ]

        else:
            products = [exact_match]

        messages.append(
            SystemMessage(
                content=(
                    "The application resolved this exact SKU "
                    "against the product catalogue:\n"
                    + json.dumps(products, indent=2)
                )
            )
        )

    # Enforce stock verification when stock is required.
    # Do not rely entirely on the LLM to remember every check.
    if stock_required:

        for product in products:

            sku = product.get("sku")

            if not sku:
                continue

            sku_key = sku.strip().upper()

            if sku_key in stock_checks:
                continue

            raw_result = check_product_stock.invoke({
                "sku": sku
            })

            result = (
                json.loads(raw_result)
                if isinstance(raw_result, str)
                else raw_result
            )

            result = apply_requested_quantity(
                result,
                requested_quantity,
            )

            stock_checks[sku_key] = result


        verification = {
            "requested_quantity": requested_quantity,
            "products": products,
            "stock_checks": list(stock_checks.values()),
        }

        messages.append(
            SystemMessage(
                content=(
                    "Use these application-verified product and "
                    "stock results for your final answer. Do not "
                    "invent availability:\n"
                    + json.dumps(verification, indent=2)
                )
            )
        )

        answer = str(llm.invoke(messages).content)

    return {
        "answer": answer,
        "products": products,
        "stock_checks": list(stock_checks.values()),
    }


def answer_product_question(
    question: str,
    requested_items: list[dict] | None = None,
    intent: str = "product_inquiry",
) -> dict:

    # Retrieve company documents once for the complete enquiry.
    documents = search_company_documents(question)

    requested_items = requested_items or []

    if intent == "quotation_request":

        if not requested_items:
            return {
                "success": False,
                "answer": "No requested products were supplied.",
                "selected_products": [],
                "stock_checks": [],
            }

        if len(requested_items) > 3:
            return {
                "success": False,
                "answer": (
                    "A quotation can contain up to three "
                    "distinct products."
                ),
                "selected_products": [],
                "stock_checks": [],
            }

        selected_by_sku = {}
        all_stock_checks = {}
        answers = []

        for item in requested_items:

            product_query = item["product_query"]
            supplied_sku = item.get("sku")
            quantity = item.get("quantity")

            if quantity is None:
                return {
                    "success": False,
                    "answer": (
                        f"Quantity is missing for {product_query}."
                    ),
                    "selected_products": [],
                    "stock_checks": list(
                        all_stock_checks.values()
                    ),
                }

            item_question = (
                f"{question}\n\n"
                f"Find this specific requested product: "
                f"{product_query}\n"
                f"Requested quantity: {quantity}\n"
            )

            if supplied_sku:
                item_question += (
                    f"Exact requested SKU: {supplied_sku}\n"
                )


            result = run_product_agent(
                question=item_question,
                documents=documents,
                requested_quantity=quantity,
                requested_sku=supplied_sku,
            )

            answers.append(result["answer"])

            products = result["products"]

            if supplied_sku:
                selected = next(
                    (
                        product for product in products
                        if product["sku"].strip().upper()
                        == supplied_sku.strip().upper()
                    ),
                    None,
                )
            else:
                # Simplified policy: use the highest-ranked match.
                selected = products[0] if products else None

            if selected is None:
                return {
                    "success": False,
                    "answer": (
                        f"No matching catalogue product found "
                        f"for {product_query}."
                    ),
                    "selected_products": [],
                    "stock_checks": list(
                        all_stock_checks.values()
                    ),
                }

            sku = selected["sku"].strip().upper()

            stock = next(
                (
                    check for check in result["stock_checks"]
                    if check.get("sku", "").strip().upper() == sku
                ),
                None,
            )

            if (
                stock is None
                or stock.get("found") is False
                or stock.get("stock_quantity") is None
                or stock.get("quantity_sufficient") is not True
            ):
                return {
                    "success": False,
                    "answer": (
                        f"Stock could not be verified or is "
                        f"insufficient for {product_query}."
                    ),
                    "selected_products": [],
                    "stock_checks": list(
                        all_stock_checks.values()
                    ),
                }

            all_stock_checks[sku] = stock

            if sku not in selected_by_sku:
                selected_by_sku[sku] = {
                    "sku": sku,
                    "quantity": 0,
                }

            selected_by_sku[sku]["quantity"] += quantity

            # Check combined quantities for repeated SKUs.
            if (
                selected_by_sku[sku]["quantity"]
                > int(stock["stock_quantity"])
            ):
                return {
                    "success": False,
                    "answer": (
                        f"Insufficient combined stock for {sku}."
                    ),
                    "selected_products": [],
                    "stock_checks": list(
                        all_stock_checks.values()
                    ),
                }

        answer = "\n\n".join(answers)

        return {
            "success": True,
            "answer": _add_sources(answer, documents),
            "products": list(selected_by_sku.values()),
            "selected_products": list(selected_by_sku.values()),
            "stock_checks": list(all_stock_checks.values()),
        }

    # Normal product enquiry: recommend no more than three.
    answers = []
    matched_products = []
    stock_checks = {}

    if requested_items:

        for item in requested_items[:3]:

            item_question = (
                f"{question}\n\n"
                f"Focus on: {item['product_query']}"
            )

            if item.get("sku"):
                item_question += f"\nSKU: {item['sku']}"

            result = run_product_agent(
                question=item_question,
                documents=documents,
                requested_quantity=item.get("quantity"),
                requested_sku=item.get("sku"),
            )

            answers.append(result["answer"])
            matched_products.extend(result["products"])

            for stock in result["stock_checks"]:
                sku = stock.get("sku", "").strip().upper()
                if sku:
                    stock_checks[sku] = stock

    else:

        result = run_product_agent(
            question=question,
            documents=documents,
        )

        answers.append(result["answer"])
        matched_products.extend(result["products"])

        for stock in result["stock_checks"]:
            sku = stock.get("sku", "").strip().upper()
            if sku:
                stock_checks[sku] = stock

    # Remove duplicate catalogue results and enforce the
    # assignment's maximum of three recommendations.
    unique_products = {}

    for product in matched_products:
        sku = product.get("sku")
        if sku:
            unique_products.setdefault(sku.upper(), product)

    return {
        "success": True,
        "answer": _add_sources(
            "\n\n".join(answers),
            documents,
        ),
        "products": list(unique_products.values())[:3],
        "selected_products": [],
        "stock_checks": list(stock_checks.values()),
    }


def _add_sources(
    answer: str,
    documents: list[dict],
) -> str:

    sources = sorted({
        document["source"]
        for document in documents
    })

    if not sources:
        return answer

    return (
        f"{answer.rstrip()}\n\n"
        "Sources:\n"
        + "\n".join(f"- {source}" for source in sources)
    )
