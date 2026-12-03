import logging
from typing import Annotated, Any, Literal

from pydantic import Field

from mcp.server import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp.types import ToolAnnotations

from app.crm.storage import (
    initialize_database,
    create_lead as save_lead,
    get_lead as fetch_lead,
    update_lead_enquiry as save_lead_enquiry,
    update_lead_quotation as attach_lead_quotation,
    update_lead_status as change_lead_status,
    list_leads as fetch_leads,
    create_followup_draft,
    list_followup_drafts,
)

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

mcp = MCPServer(
    "BrightBench CRM",
    instructions=(
        "CRM service for creating, retrieving and updating "
        "BrightBench sales leads and follow-up drafts. "
        "Use these tools to interact with the CRM data."
    ),
)


@mcp.tool(
    title="Create or Retrieve CRM Lead",
    annotations=ToolAnnotations(
        read_only_hint=False,
        destructive_hint=False,
        idempotent_hint=False,
        open_world_hint=False,
    ),
    structured_output=True,
)
def create_lead(
    customer_name: str,
    workflow_thread_id: str,
    enquiry_message: str,
    enquiry: dict[str, Any],
    lead_score: Annotated[int, Field(ge=0, le=100)],
    status: Literal["New", "Approved", "Rejected"],
    email: str | None = None,
    company: str | None = None,
    quotation: dict[str, Any] | None = None,
    approval_notes: str | None = None,
) -> dict[str, Any]:
    """
    Create or retrieve one CRM lead for a workflow thread.

    Persists the extracted enquiry, lead score, optional quotation
    and final approval status.
    """

    # Validate the quotation's required fields before persistence.
    if quotation is not None:
        quote_reference = quotation.get("quote_reference")
        grand_total = quotation.get("grand_total")

        if (
            not isinstance(quote_reference, str)
            or not quote_reference.strip()
        ):
            raise ToolError(
                "Quotation must contain a non-empty quote_reference."
            )

        if grand_total is None:
            raise ToolError(
                "Quotation must contain a grand_total."
            )

    try:
        # 1. Create the lead once per workflow thread,
        #    or retrieve its existing record.
        lead = save_lead(
            customer_name=customer_name,
            email=email,
            company=company,
            workflow_thread_id=workflow_thread_id,
            enquiry_message=enquiry_message,
        )

        lead_id = lead["lead_id"]

        # 2. Save the extracted enquiry and lead score.
        save_lead_enquiry(
            lead_id=lead_id,
            enquiry_message=enquiry_message,
            enquiry=enquiry,
            lead_score=lead_score,
        )

        # 3. Attach the quotation when one was generated.
        if quotation is not None:
            attach_lead_quotation(
                lead_id=lead_id,
                quote_reference=quotation["quote_reference"],
                quotation_total=quotation["grand_total"],
                quotation=quotation,
            )

        # 4. Persist the approval outcome.
        return change_lead_status(
            lead_id=lead_id,
            status=status,
            lead_score=lead_score,
            approval_notes=approval_notes,
        )

    except ValueError as exc:
        raise ToolError(str(exc)) from exc


@mcp.tool(
    title="Get CRM Lead",
    annotations=ToolAnnotations(
        read_only_hint=True,
        open_world_hint=False,
    ),
    structured_output=True,
)
def get_lead(
    lead_id: str,
) -> dict[str, Any]:
    """Retrieve one CRM lead using its unique lead ID."""

    try:
        return fetch_lead(lead_id)

    except ValueError as exc:
        raise ToolError(str(exc)) from exc


@mcp.tool(
    title="Update CRM Lead Status",
    annotations=ToolAnnotations(
        read_only_hint=False,
        destructive_hint=False,
        idempotent_hint=False,
        open_world_hint=False,
    ),
    structured_output=True,
)
def update_lead_status(
    lead_id: str,
    status: Literal["New", "Approved", "Rejected", "Won", "Lost"],
    lead_score: Annotated[
        int | None,
        Field(ge=0, le=100),
    ] = None,
    approval_notes: str | None = None,
) -> dict[str, Any]:
    """
    Update a lead's sales status.

    Optionally update its lead score and approval notes.
    """

    try:
        return change_lead_status(
            lead_id=lead_id,
            status=status,
            lead_score=lead_score,
            approval_notes=approval_notes,
        )

    except ValueError as exc:
        raise ToolError(str(exc)) from exc


@mcp.tool(
    title="List CRM Leads",
    annotations=ToolAnnotations(
        read_only_hint=True,
        open_world_hint=False,
    ),
    structured_output=True,
)
def list_leads(
    status: Literal["New", "Approved", "Rejected", "Won", "Lost"]
    | None = None,
) -> dict[str, Any]:
    """List CRM leads, optionally filtered by their sales status."""

    try:
        return {
            "leads": fetch_leads(status)
        }

    except ValueError as exc:
        raise ToolError(str(exc)) from exc


@mcp.tool(
    title="Save Follow-up Draft",
    annotations=ToolAnnotations(
        read_only_hint=False,
        destructive_hint=False,
        idempotent_hint=False,
        open_world_hint=False,
    ),
    structured_output=True,
)
def save_followup_draft(
    lead_id: str,
    subject: str,
    body: str,
    channel: str = "email",
) -> dict[str, Any]:
    """
    Save a follow-up draft for an approved CRM lead.

    This operation saves a draft only. It does not send an email.
    """

    try:
        return create_followup_draft(
            lead_id=lead_id,
            subject=subject,
            body=body,
            channel=channel,
        )

    except ValueError as exc:
        raise ToolError(str(exc)) from exc


@mcp.tool(
    title="List Follow-up Drafts",
    annotations=ToolAnnotations(
        read_only_hint=True,
        open_world_hint=False,
    ),
    structured_output=True,
)
def list_followup_drafts_tool(
    lead_id: str | None = None,
) -> dict[str, Any]:
    """List saved follow-up drafts, optionally filtered by lead ID."""

    return {
        "drafts": list_followup_drafts(lead_id)
    }


if __name__ == "__main__":
    initialize_database()

    logger.info("Starting BrightBench CRM MCP server.")

    mcp.run(
        transport="streamable-http",
        host="127.0.0.1",
        port=8001,
    )
