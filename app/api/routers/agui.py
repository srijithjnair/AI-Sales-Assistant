import logging
from datetime import datetime, timezone

from fastapi import APIRouter, HTTPException, Request
from fastapi.encoders import jsonable_encoder
from fastapi.responses import StreamingResponse
from langgraph.types import Command
from pydantic import BaseModel, ConfigDict, EmailStr, Field, StrictBool, StrictStr, ValidationError

from ag_ui.core import (
    PROTOCOL_VERSION,
    RunAgentInput,
    RunStartedEvent,
    StateSnapshotEvent,
    RunFinishedEvent,
    RunErrorEvent,
)
from ag_ui.encoder import EventEncoder

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/agui", tags=["AG-UI"])


class CustomerContext(BaseModel):
    customer_name: str = Field(
        alias="customerName", min_length=2, max_length=100
    )
    customer_email: EmailStr = Field(alias="customerEmail")

    model_config = ConfigDict(extra="forbid", populate_by_name=True)


class ApprovalPayload(BaseModel):
    approved: StrictBool
    notes: StrictStr = Field(default="", max_length=1000)

    model_config = ConfigDict(extra="forbid")


def timestamp_ms() -> int:
    return int(datetime.now(timezone.utc).timestamp() * 1000)

def latest_user_message(input_data: RunAgentInput) -> str:
    if not input_data.messages or input_data.messages[-1].role != "user":
        raise HTTPException(422, "The latest message must be from the user.")

    content = input_data.messages[-1].content

    if isinstance(content, str):
        message = content.strip()

    elif isinstance(content, list):
        parts = [getattr(part, "text", None) for part in content]

        if any(not isinstance(part, str) for part in parts):
            raise HTTPException(422, "Only text messages are supported.")

        message = "\n".join(parts).strip()
    else:
        raise HTTPException(422, "Unsupported message content.")

    if not message:
        raise HTTPException(422, "Message cannot be empty.")

    return message

def customer_context(input_data: RunAgentInput) -> CustomerContext:
    props = input_data.forwarded_props

    if not isinstance(props, dict):
        raise HTTPException(422, "Customer context is required.")

    try:
        return CustomerContext.model_validate(
            props.get("brightbench", {})
        )
    except ValidationError as exc:
        raise HTTPException(422, detail=exc.errors()) from exc


@router.post("/run")
async def run_agent(input_data: RunAgentInput, http_request: Request):
    sales_graph = http_request.app.state.sales_graph #fapi req obj

    thread_id = input_data.thread_id
    run_id = input_data.run_id

    config = {
        "configurable": {
            "thread_id": thread_id,
        }
    }

    # The server's saved checkpoint is authoritative.
    # Do not trust client-supplied state for approval decisions.
    current_state = await sales_graph.aget_state(config)
    current_values = current_state.values or {}

    operation = None
    message = None
    customer = None
    approval_payload = None

    # Resume a standard AG-UI interrupt.
    if input_data.resume:
        if len(input_data.resume) != 1:
            raise HTTPException(
                422, "This workflow supports one approval interrupt at a time."
            )

        if current_values.get("status") != "awaiting_approval":
            raise HTTPException(409, "Workflow is not awaiting approval.")

        resume_entry = input_data.resume[0]

        pending_ids = {
            pending.id
            for task in current_state.tasks
            for pending in task.interrupts
        }

        if resume_entry.interrupt_id not in pending_ids:
            raise HTTPException(409, "Approval interrupt is stale or invalid.")

        if resume_entry.status != "resolved" or resume_entry.payload is None:
            raise HTTPException(
                422, "An explicit approval or rejection decision is required."
            )

        try:
            approval_payload = ApprovalPayload.model_validate(
                resume_entry.payload
            )
        except ValidationError as exc:
            raise HTTPException(422, detail=exc.errors()) from exc

        operation = "resume"

    # Continue an enquiry that needs clarification.
    elif current_values:
        if current_values.get("status") != "needs_clarification":
            raise HTTPException(409, "This workflow cannot accept new input.")

        message = latest_user_message(input_data)
        operation = "clarification"

    # Start a new enquiry.
    else:
        message = latest_user_message(input_data)
        customer = customer_context(input_data)
        operation = "new_enquiry"

    encoder = EventEncoder(
        accept=http_request.headers.get("accept")
    )

    async def event_stream():
        yield encoder.encode(
            RunStartedEvent(
                thread_id=thread_id,
                run_id=run_id,
                protocol_version=PROTOCOL_VERSION,
                timestamp=timestamp_ms(),
            )
        )

        try:
            if operation == "resume":
                result = await sales_graph.ainvoke(
                    Command(resume=approval_payload.model_dump()),
                    config=config,
                )

            elif operation == "clarification":
                result = await sales_graph.ainvoke(
                    {
                        "customer_message": message,
                        "workflow_thread_id": thread_id,
                    },
                    config=config,
                )

            else:
                result = await sales_graph.ainvoke(
                    {
                        "customer_name": customer.customer_name,
                        "customer_email": str(customer.customer_email),
                        "customer_message": message,
                        "workflow_thread_id": thread_id,
                    },
                    config=config,
                )

            snapshot = {
                "thread_id": thread_id,
                "status": result.get("status"),
                "intent": (result.get("enquiry") or {}).get("intent"),
                "response": result.get("response"),
                "missing_information": result.get(
                    "missing_information", []
                ),
                "quotation": result.get("quotation"),
                "lead": result.get("lead"),
                "followup_draft": result.get("followup_draft"),
                "saved_followup_draft": result.get("saved_followup_draft"),
                "followup_error": result.get("followup_error"),
            }

            langgraph_interrupts = result.get("__interrupt__", [])
            protocol_interrupts = []

            for interrupt in langgraph_interrupts:
                value = interrupt.value

                snapshot["status"] = "awaiting_approval"
                snapshot["approval_interrupt_id"] = interrupt.id

                protocol_interrupts.append({
                    "id": interrupt.id,
                    "reason": "quotation_approval",
                    "message": value.get(
                        "message",
                        "Sales representative approval required.",
                    ),
                    "response_schema": {
                        "type": "object",
                        "properties": {
                            "approved": {"type": "boolean"},
                            "notes": {"type": "string", "maxLength": 1000},
                        },
                        "required": ["approved"],
                        "additionalProperties": False,
                    },
                    "metadata": {
                        "brightbench": jsonable_encoder(value)
                    },
                })

            yield encoder.encode(
                StateSnapshotEvent(
                    snapshot=jsonable_encoder(snapshot),
                    timestamp=timestamp_ms(),
                )
            )

            outcome = (
                {
                    "type": "interrupt",
                    "interrupts": protocol_interrupts,
                }
                if protocol_interrupts
                else {"type": "success"}
            )

            yield encoder.encode(
                RunFinishedEvent(
                    thread_id=thread_id,
                    run_id=run_id,
                    outcome=outcome,
                    timestamp=timestamp_ms(),
                )
            )

        except Exception:
            logger.exception("AG-UI workflow execution failed.")

            yield encoder.encode(
                RunErrorEvent(
                    message="The sales workflow could not be completed.",
                    code="WORKFLOW_ERROR",
                    timestamp=timestamp_ms(),
                )
            )

    return StreamingResponse(
        event_stream(),
        media_type=encoder.get_content_type(),
        headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",
        },
    )