import asyncio
import logging

from fastapi import FastAPI

from a2a.helpers import new_task_from_user_message, new_text_message
from a2a.server.agent_execution import AgentExecutor, RequestContext
from a2a.server.events import EventQueue
from a2a.server.request_handlers import DefaultRequestHandler
from a2a.server.routes import create_agent_card_routes, create_jsonrpc_routes
from a2a.server.tasks.inmemory_task_store import InMemoryTaskStore
from a2a.server.tasks.task_updater import TaskUpdater
from a2a.types import AgentCapabilities, AgentCard, AgentInterface, AgentSkill, Part, TaskState

from app.schemas.followup import FollowUpRequest
from app.agents.followup_agent import generate_followup_draft


logger = logging.getLogger(__name__)


class FollowUpAgentExecutor(AgentExecutor):

    async def execute(
    self,
    context: RequestContext,
    event_queue: EventQueue,
    ) -> None:

        task = context.current_task

        if task is None:
            if context.message is None:
                raise ValueError("A2A message is missing.")

            task = new_task_from_user_message(context.message)
            await event_queue.enqueue_event(task)

        updater = TaskUpdater(
            event_queue,
            task.id,
            task.context_id,
        )

        try:
            await updater.update_status(
                state=TaskState.TASK_STATE_WORKING,
                message=new_text_message(
                    "Preparing your follow-up draft..."
                ),
            )

            followup_request = FollowUpRequest.model_validate_json(
                context.get_user_input()
            )

            draft = await asyncio.to_thread(
                generate_followup_draft,
                followup_request.model_dump(mode="json"),
            )

            #returns the draft generated
            await updater.add_artifact(
                parts=[
                    Part(text=draft.model_dump_json())
                ],
                name="followup_draft",
                last_chunk=True,
            )
            #Artifact: The actual output — the generated email draft.
            
            #Task status: The execution state — the task is completed.
            await updater.complete(
                message=new_text_message(
                    "Follow-up draft generated."
                )
            )

        except Exception:
            logger.exception("Follow-up Agent failed")

            await updater.failed(
                message=new_text_message(
                    "Could not generate follow-up draft."
                )
            )

    async def cancel(
        self,
        context: RequestContext,
        event_queue: EventQueue,
    ) -> None:

        if context.task_id and context.context_id:
            updater = TaskUpdater(
                event_queue,
                context.task_id,
                context.context_id,
            )
            await updater.cancel()


# This is the public description of the Follow-up Agent.
agent_card = AgentCard(
    name="BrightBench Follow-up Agent",
    description=(
        "Generates personalised follow-up email drafts "
        "for approved BrightBench quotations."
    ),
    version="1.0.0",
    capabilities=AgentCapabilities(
        streaming=True,
        push_notifications=False,
    ),
    default_input_modes=["text/plain"],
    default_output_modes=["text/plain"],
    supported_interfaces=[
        AgentInterface(
            protocol_binding="JSONRPC",
            protocol_version="1.0",
            url="http://127.0.0.1:8002/a2a",
        )
    ],
    skills=[
        AgentSkill(
            id="generate_followup",
            name="Generate Follow-up Draft",
            description=(
                "Generates a personalised email draft "
                "from approved lead and quotation details."
            ),
            tags=["follow-up", "sales", "email", "quotation"],
            examples=[
                "Prepare a follow-up draft for this approved quotation."
            ],
        )
    ],
)


request_handler = DefaultRequestHandler(
    agent_executor=FollowUpAgentExecutor(),
    task_store=InMemoryTaskStore(),
    agent_card=agent_card,
)

routes = []
routes.extend(create_agent_card_routes(agent_card))
routes.extend(
    create_jsonrpc_routes(
        request_handler,
        rpc_url="/a2a",
    )
)

app = FastAPI(routes=routes)