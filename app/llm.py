# Connects the application to Ollama.

import os

from dotenv import load_dotenv
from langchain_ollama import ChatOllama


load_dotenv()

model_name = os.getenv("OLLAMA_MODEL")

if not model_name:
    raise RuntimeError(
        "OLLAMA_MODEL is missing. "
        "Please configure it in the .env file."
    )

try:
    num_ctx = int(os.getenv("OLLAMA_NUM_CTX", "2048"))
except ValueError as exc:
    raise RuntimeError(
        "OLLAMA_NUM_CTX must be a valid integer."
    ) from exc

if num_ctx < 512:
    raise RuntimeError(
        "OLLAMA_NUM_CTX must be at least 512."
    )

llm = ChatOllama(
    model=model_name,
    base_url=os.getenv(
        "OLLAMA_BASE_URL",
        "http://localhost:11434",
    ),
    temperature=0,
    num_ctx=num_ctx,
)