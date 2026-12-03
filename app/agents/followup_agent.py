from langchain_core.prompts import ChatPromptTemplate

from app.llm import llm
from app.schemas.followup import FollowUpDraft, FollowUpRequest


FOLLOWUP_SYSTEM_PROMPT = """
You are the Follow-up Agent for BrightBench Office Solutions.

Your job is to prepare a personalised follow-up email draft
after a sales representative has approved a quotation.

RULES:

- Address the customer by name when provided.
- Refer to the actual quotation reference.
- Mention the products and quantities in the quotation.
- Keep the tone professional, friendly and helpful.
- Invite the customer to ask questions or discuss changes.
- Never invent discounts, prices, delivery dates or promises.
- Never claim that an email has been sent.
- This is only a draft for a sales representative to review.
- Do not include facts that are absent from the supplied data.

Return only the fields required by the output schema.
"""

FOLLOWUP_PROMPT = ChatPromptTemplate.from_messages([
    ("system", FOLLOWUP_SYSTEM_PROMPT),
    (
        "human",
        "Prepare a follow-up email using these approved sales details:\n\n"
        "{sales_context}",
    ),
])

structured_llm = llm.with_structured_output(
    FollowUpDraft,
    method="json_schema",
)

followup_chain = FOLLOWUP_PROMPT | structured_llm


def generate_followup_draft(sales_context: dict) -> FollowUpDraft:
    request = FollowUpRequest.model_validate(sales_context)

    return followup_chain.invoke({
        "sales_context": request.model_dump_json(
            exclude_none=True
        ),
    })