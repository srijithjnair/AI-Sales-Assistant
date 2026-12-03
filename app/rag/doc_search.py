
import os
from functools import lru_cache
from app.data.data_access import COMPANY_DOCS_DIR

from dotenv import load_dotenv
from langchain_core.documents import Document
from langchain_core.vectorstores import InMemoryVectorStore
from langchain_ollama import OllamaEmbeddings
from langchain_text_splitters import RecursiveCharacterTextSplitter



load_dotenv()

DOCUMENT_DIR = COMPANY_DOCS_DIR

#That means the index is built once per running Python process and reused.
#remembers the result returned by a function
@lru_cache(maxsize=1)#no arg, so 1 is enough
def get_vector_store():

    documents = []

    for file_path in sorted(DOCUMENT_DIR.glob("*.md")):

        content = file_path.read_text(encoding="utf-8")

        documents.append(
            Document(
                page_content=content,
                metadata={"source": file_path.name},
            )#each file converted into a lc doc
        )

    if not documents:
        raise FileNotFoundError(
            f"No Markdown documents found in {DOCUMENT_DIR}"
        )

    # Divide documents into smaller searchable sections.
    splitter = RecursiveCharacterTextSplitter(
        chunk_size=700,
        chunk_overlap=100,
    )

    chunks = splitter.split_documents(documents)

    # Generate embeddings locally using Ollama.
    embeddings = OllamaEmbeddings(
        model=os.getenv(
            "OLLAMA_EMBEDDING_MODEL",
            "nomic-embed-text",
        ),
        base_url=os.getenv(
            "OLLAMA_BASE_URL",
            "http://localhost:11434",
        ),
    )

    # Build the in-memory vector index.
    return InMemoryVectorStore.from_documents(
        chunks,
        embeddings,
    )


def search_company_documents(
    query: str,
    limit: int = 4,
) -> list[dict]:

    if not query.strip():
        return []

    vector_store = get_vector_store()

    results = vector_store.similarity_search(
        query,
        k=limit,
    )

    return [
        {
            "content": document.page_content,
            "source": document.metadata["source"],
        }
        for document in results
    ]
