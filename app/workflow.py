import logging
import asyncio
from decimal import Decimal
from typing import Literal, TypedDict

from langgraph.graph import StateGraph, START, END
from langgraph.types import interrupt

from app.mcp.crm_client import call_crm_tool
from app.crm.lead_scoring import calculate_lead_score, calculate_initial_lead_score
from app.agents.enquiry_agent import extract_enquiry
from app.agents.product_agent import answer_product_question
from app.agents.quotation_agent import create_quotation
from app.schemas.quotations import QuotationRequest, QuotationItemInput
from app.a2a.followup_client import request_followup_draft

logger = logging.getLogger(__name__)


class SalesState(TypedDict, total=False):
    # Customer details
    customer_name: str
    customer_email: str | None
    customer_company: str | None
    workflow_thread_id: str

    # Conversation
    customer_message: str
    conversation_history: list[str]

    # Enquiry extraction
    enquiry: dict
    missing_information: list[str]

    # Product handling
    selected_products: list[dict]

    # Quotation
    quotation: dict | None

    # Workflow result
    status: str
    response: str

    # CRM lead
    crm_lead_id: str
    lead: dict

    # Sales representative approval
    approval_decision: bool
    approval_notes: str

    # Follow-up
    followup_draft: dict
    saved_followup_draft: dict
    followup_error: str


async def enquiry_node(state: SalesState) -> dict:

    history = list(
        state.get("conversation_history", [])
    )

    current_message = state["customer_message"].strip()

    # Information requested during the previous invocation.
    previous_missing = list(
        state.get("missing_information", [])
    )

    conversation = "\n".join(
        history + [current_message]
    )

    enquiry = await asyncio.to_thread(
        extract_enquiry,
        conversation,
        previous_missing,
    )

    print("\n--- ENQUIRY DEBUG ---")
    print("Previous history count:", len(history))
    print("Pending information:", previous_missing)
    print("Current message:", current_message)
    print("Extracted items:", enquiry.requested_items)
    print("Extracted city:", repr(enquiry.destination_city))
    print("Missing information:", enquiry.missing_information)
    print("---------------------\n")

    return {
        "conversation_history": history + [current_message],
        "enquiry": enquiry.model_dump(mode="json"),
        "missing_information": enquiry.missing_information,
    }


def clarification_node(state: SalesState) -> dict:
    missing = state["missing_information"]

    return {
        "status": "needs_clarification",
        "response": (
            "Could you please provide the following information: "
            + ", ".join(missing)
            + "?"
        ),
    }


def unsupported_node(state: SalesState) -> dict:
    return {
        "status": "unsupported_intent",
        "response": (
            "I can currently help with product enquiries, "
            "product recommendations and quotations."
        ),
    }


async def product_node(state: SalesState) -> dict:

    enquiry = state["enquiry"]

    conversation = "\n".join(
        state.get("conversation_history", [])
    )

    question = (
        f"Customer enquiry:\n{conversation}\n\n"
        f"Intent: {enquiry['intent']}\n"
        f"Summary: {enquiry['summary']}\n"
    )

    if enquiry.get("budget"):
        question += f"Budget: {enquiry['budget']}\n"

    if enquiry.get("requirements"):
        question += (
            "Requirements: "
            + ", ".join(enquiry["requirements"])
        )

    try:
        result = await asyncio.to_thread(
            answer_product_question,
            question=question,
            requested_items=enquiry.get("requested_items", []),
            intent=enquiry["intent"],
        )

    except Exception:
        logger.exception("Product processing failed.")

        return {
            "selected_products": [],
            "status": "product_service_error",
            "response": (
                "Product information is temporarily unavailable. "
                "Please try again later."
            ),
        }

    return {
        "selected_products": result["selected_products"],
        "status": (
            "product_ready"
            if result["success"]
            else "product_validation_failed"
        ),
        "response": result["answer"],
    }


async def quotation_node(state: SalesState) -> dict:
    enquiry = state["enquiry"]
    selected_products = state["selected_products"]

    try:
        request = QuotationRequest(
            customer_name=state["customer_name"],
            company=state.get("customer_company"),
            destination_city=enquiry["destination_city"],
            items=[
                QuotationItemInput(**item)
                for item in selected_products
            ],
            discount_percent=Decimal("0"),
        )

        quotation = await create_quotation(
            request,
            workflow_thread_id=state["workflow_thread_id"],
        )

        quotation_data = quotation.model_dump(mode="json")

        return {
            "quotation": quotation_data,
            "status": "awaiting_approval",
                "response": (
                    "Your quotation has been generated.\n"
                    f"Grand total: INR {quotation_data['grand_total']}\n"
                    f"Estimated delivery: "
                    f"{quotation_data['estimated_delivery_days']} days.\n"
                    "Waiting for sales representative approval."
                ),
        }

    except ValueError as exc:
        return {
            "quotation": None,
            "status": "quotation_failed",
            "response": str(exc),
        }

    except Exception:
        logger.exception("Quotation generation failed.")

        return {
            "quotation": None,
            "status": "quotation_failed",
            "response": (
                "I could not complete the quotation because "
                "the delivery estimate or another service "
                "was unavailable. Please try again."
            ),
        }


def approval_node(state: SalesState) -> dict:
    decision = interrupt({
        "type": "quotation_approval",
        "message": (
            "Please review this quotation and approve or reject it."
        ),
        "workflow_thread_id": state["workflow_thread_id"],
        "quotation": state["quotation"],
    })

    if not isinstance(decision, dict):
        raise ValueError("Invalid approval decision.")

    approved = decision.get("approved")

    if not isinstance(approved, bool):
        raise ValueError(
            "Approval decision must be true or false."
        )

    notes = decision.get("notes") or ""

    return {
        "approval_decision": approved,
        "approval_notes": notes,
        "status": "approved" if approved else "rejected",
        "response": (
            "Quotation approved by the sales representative."
            if approved
            else "Quotation rejected by the sales representative."
        ),
    }


async def create_lead_node(state: SalesState) -> dict:

    thread_id = state["workflow_thread_id"]
    enquiry = state.get("enquiry", {})
    quotation = state.get("quotation")
    decision = state.get("approval_decision")

    if decision is True:
        lead_status = "Approved"
    elif decision is False:
        lead_status = "Rejected"
    else:
        lead_status = "New"

    lead_score = calculate_lead_score(quotation, enquiry)
    

    lead = await call_crm_tool(
        "create_lead",
        {
            "customer_name": state["customer_name"],
            "email": state.get("customer_email"),
            "company": state.get("customer_company"),
            "workflow_thread_id": thread_id,
            "enquiry_message": "\n".join(state.get("conversation_history", [])),
            "enquiry": enquiry,
            "quotation": quotation,
            "lead_score": lead_score,
            "status": lead_status,
            "approval_notes": state.get("approval_notes"),
        },
    )

    if (
        not isinstance(lead, dict)
        or not lead.get("lead_id")
        or lead.get("workflow_thread_id") != thread_id
    ):
        raise RuntimeError(
            "CRM did not create or retrieve the expected lead."
        )

    return {
        "crm_lead_id": lead["lead_id"],
        "lead": lead,
        "lead_score": lead_score,
        "lead_status": lead_status,
    }


async def followup_node(state: SalesState) -> dict:

    draft = None
    lead_id = state.get("crm_lead_id")

    try:
        if state.get("approval_decision") is not True:
            raise ValueError(
                "Follow-up is only available after quotation approval."
            )

        if not lead_id:
            raise ValueError("CRM lead ID is missing.")

        lead = state.get("lead", {})
        enquiry = state.get("enquiry", {})

        quotation = state.get("quotation") or lead.get("quotation")

        sales_context = {
            "customer_name": (
                lead.get("customer_name")
                or state["customer_name"]
            ),
            "company": (
                lead.get("company")
                or state.get("customer_company")
            ),
            "lead_summary": enquiry.get("summary"),
            "quotation": quotation,
        }

        draft = await request_followup_draft(sales_context)

        saved_draft = await call_crm_tool(
            "save_followup_draft",
            {
                "lead_id": lead_id,
                "channel": "email",
                "subject": draft["subject"],
                "body": draft["body"],
            },
        )

        if (
            not isinstance(saved_draft, dict)
            or not saved_draft.get("draft_id")
            or saved_draft.get("lead_id") != lead_id
            or saved_draft.get("status") != "Draft"
        ):
            raise RuntimeError(
                "\n\nThe follow-up draft was generated, but CRM did not confirm that it was saved."
            )

        return {
            "followup_draft": draft,
            "saved_followup_draft": saved_draft,
            "response": (
                state.get("response", "")
                + "\n\nFollow-up email draft generated and saved. "
                "It has not been sent."
            ),
        }

    except Exception as exc:
        logger.exception(
            "Follow-up draft processing failed for lead %s.",
            lead_id,
        )

        result = {
            "followup_error": str(exc),
            "response": (
                state.get("response", "")
                + (
                    "\n\nThe follow-up draft was generated, "
                    "but could not be saved to CRM."
                    if draft is not None
                    else "\n\nThe approved lead was saved, but "
                    "the follow-up draft could not be generated."
                )
            ),
        }

        # Preserve the generated draft if CRM persistence failed.
        if draft is not None:
            result["followup_draft"] = draft

        return result
    

#conditional routing
def route_after_enquiry(
    state: SalesState,
) -> Literal["clarification", "product", "unsupported"]:

    if state.get("missing_information"):
        return "clarification"

    intent = state["enquiry"]["intent"]

    if intent in {
        "product_inquiry",
        "quotation_request",
    }:
        return "product"

    return "unsupported"

def route_after_product(
    state: SalesState,
) -> Literal["quotation", "create_lead"]:

    if (
        state["enquiry"]["intent"] == "quotation_request"
        and state.get("status") == "product_ready"
        and state.get("selected_products")
    ):
        return "quotation"

    return "create_lead"

def route_after_lead(
    state: SalesState,
) -> Literal["followup", "done"]:

    if state.get("status") == "approved":
        return "followup"

    return "done"

#builder
builder = StateGraph(SalesState)

builder.add_node("enquiry", enquiry_node)
builder.add_node("clarification", clarification_node)
builder.add_node("unsupported", unsupported_node)
builder.add_node("product", product_node)
builder.add_node("quotation", quotation_node)
builder.add_node("approval", approval_node)
builder.add_node("create_lead", create_lead_node)
builder.add_node("followup", followup_node)

builder.add_edge(START, "enquiry")

builder.add_conditional_edges(
    "enquiry",
    route_after_enquiry,
    {
        "clarification": "clarification",
        "product": "product",
        "unsupported": "unsupported",
    },
)

builder.add_edge("clarification", END)
builder.add_edge("unsupported", END)

builder.add_conditional_edges(
    "product",
    route_after_product,
    {
        "quotation": "quotation",
        "create_lead": "create_lead",
    },
)

builder.add_edge("quotation", "approval")

builder.add_edge("approval", "create_lead")

builder.add_conditional_edges(
    "create_lead",
    route_after_lead,
    {
        "followup": "followup",
        "done": END,
    },
)

builder.add_edge("followup", END)


def build_sales_graph(checkpointer):
    return builder.compile(
        checkpointer=checkpointer
    )