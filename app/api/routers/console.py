import logging

from typing import Literal

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from app.mcp.crm_client import call_crm_tool


logger = logging.getLogger(__name__)

router = APIRouter(
    prefix="/console",
    tags=["Sales Console"],
)


class LeadOutcomeRequest(BaseModel):
    status: Literal["Won", "Lost"]


async def call_crm(
    tool_name: str,
    arguments: dict,
):
    try:
        return await call_crm_tool(
            tool_name,
            arguments,
        )

    except Exception as exc:

        logger.exception(
            "CRM operation %s failed.",
            tool_name,
        )

        raise HTTPException(
            status_code=502,
            detail="CRM service is unavailable.",
        ) from exc


@router.get("/leads")
async def get_console_leads():

    result = await call_crm("list_leads", {})
    return result["leads"]


@router.get("/followup-drafts")
async def get_console_followup_drafts(
    lead_id: str | None = None,
):

    arguments = {}

    if lead_id:
        arguments["lead_id"] = lead_id

    result = await call_crm(
        "list_followup_drafts_tool",
        arguments,
    )
    return result["drafts"]


@router.patch("/leads/{lead_id}/status")
async def update_console_lead_status(
    lead_id: str,
    request: LeadOutcomeRequest,
):

    lead = await call_crm(
        "get_lead",
        {"lead_id": lead_id},
    )

    if not lead:
        raise HTTPException(
            status_code=404,
            detail="Lead not found.",
        )

    if lead.get("status") == "Rejected":
        raise HTTPException(
            status_code=409,
            detail="A rejected lead cannot be assigned a sales outcome here.",
        )

    return await call_crm(
        "update_lead_status",
        {
            "lead_id": lead_id,
            "status": request.status,
        },
    )