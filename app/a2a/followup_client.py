import os
import logging
from uuid import uuid4

import httpx
from pydantic import ValidationError

from a2a.client import A2ACardResolver, ClientConfig, create_client
from a2a.helpers import get_artifact_text
from a2a.types import Message, Part, Role, SendMessageRequest, TaskState

from app.schemas.followup import FollowUpRequest, FollowUpDraft


FOLLOWUP_A2A_URL = os.getenv(
    "FOLLOWUP_A2A_URL",
    "http://127.0.0.1:8002",
)

logger = logging.getLogger(__name__)

#validation
async def request_followup_draft(sales_context: dict) -> dict:

    validated_context = FollowUpRequest.model_validate(
        sales_context
    )

    timeout = httpx.Timeout(
        connect=10.0,
        read=180.0,
        write=30.0,
        pool=10.0,
    )

    async with httpx.AsyncClient(timeout=timeout) as http_client:

        #discover the remote followup agent
        resolver = A2ACardResolver(
            http_client,
            FOLLOWUP_A2A_URL,
        )

        agent_card = await resolver.get_agent_card()

        client_config = ClientConfig(
            streaming=True,
            httpx_client=http_client,
            supported_protocol_bindings=["JSONRPC"],
        )

        #Creates the A2A client using the discovered Agent Card.
        client = await create_client(
            agent_card,
            client_config=client_config,
        )

        #Creates the message with IDs, role and content.
        try:
            message = Message(
                role=Role.ROLE_USER,
                message_id=uuid4().hex,
                context_id=uuid4().hex,
                parts=[
                    Part(
                        text=validated_context.model_dump_json(),
                    )
                ],
            )

            request = SendMessageRequest(message=message)

            task_seen = False
            task_state = None
            draft_text = None

            stream = client.send_message(request)

            async for event in stream:

                # The A2A task must be the first event.
                if event.HasField("task"):
                    if task_seen:
                        raise RuntimeError("A2A returned an unexpected second task.")

                    task_seen = True
                    task_state = event.task.status.state

                elif not task_seen:
                    raise RuntimeError(
                        "A2A stream did not begin with a task."
                    )

                elif event.HasField("artifact_update"):
                    draft_text = get_artifact_text(
                        event.artifact_update.artifact
                    )

                elif event.HasField("status_update"):
                    task_state = event.status_update.status.state

                    logger.info(
                        "Follow-up Agent status: %s",
                        TaskState.Name(task_state),
                    )

                    if task_state in {
                        TaskState.TASK_STATE_FAILED,
                        TaskState.TASK_STATE_CANCELED,
                        TaskState.TASK_STATE_REJECTED,
                    }:
                        raise RuntimeError(
                            f"Follow-up Agent did not succeed: "
                            f"{TaskState.Name(task_state)}"
                        )

                else:
                    raise RuntimeError(
                        "Follow-up Agent returned an unexpected event."
                    )

            if not task_seen:
                raise RuntimeError("Follow-up Agent returned no task.")

            if task_state != TaskState.TASK_STATE_COMPLETED:
                state_name = (
                    TaskState.Name(task_state)
                    if task_state is not None
                    else "unknown"
                )
                raise RuntimeError(
                    f"Follow-up Agent did not complete successfully: {state_name}"
                )

            if not draft_text:
                raise RuntimeError("Follow-up Agent returned no draft.")

            try:
                draft = FollowUpDraft.model_validate_json(draft_text)
            
            except ValidationError as exc:
                raise RuntimeError(
                    "Follow-up Agent returned an invalid draft."
                ) from exc

            return draft.model_dump(mode="json")

        finally:
            await client.close()