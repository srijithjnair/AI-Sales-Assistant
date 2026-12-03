# AI Sales Assistant

An end-to-end AI sales workflow for **BrightBench Office Solutions**. The application converts customer enquiries into product recommendations or quotations, obtains human approval, stores leads in CRM, and generates follow-up email drafts.

## What the Assignment Implements

- Conversational enquiry extraction with structured product, budget, requirement, quantity, and delivery-city details.
- Clarification questions when required quotation information is missing.
- Product catalogue search and stock verification.
- Quotation calculation with line items, 18% GST, delivery charges, and validity date.
- Human-in-the-loop quotation approval.
- Lead scoring and persistent CRM storage.
- Approved-quotation follow-up email generation.
- A React sales dashboard for leads, quotations, drafts, and outcomes.
- Persistent LangGraph workflow checkpoints.

## System Architecture

```text
React / AG-UI Frontend
        |
        v
FastAPI Main Application (:8000)
        |
        +--> LangGraph Sales Workflow
        |      Enquiry -> Product -> Quotation -> Approval
        |                     -> CRM -> Follow-up
        |
        +--> MCP CRM Service (:8001)
        |      SQLite lead and follow-up persistence
        |
        +--> UTCP Delivery Service (:8000/delivery)
        |      Mock delivery estimate and charge
        |
        +--> A2A Follow-up Agent (:8002)
               JSON-RPC follow-up draft generation
```

### Workflow

1. The Enquiry Agent interprets the customer's message and structured intent.
2. Missing quotation fields trigger a clarification step.
3. The Product Agent searches the catalogue and verifies stock.
4. The Quotation Agent calculates the subtotal, GST, delivery charge, and grand total.
5. LangGraph interrupts the workflow until a sales representative approves or rejects the quotation.
6. The CRM receives the enquiry, lead score, quotation, and approval result.
7. Approved leads generate a follow-up email draft through the A2A service.
8. The sales console lets representatives review leads and mark approved opportunities as `Won` or `Lost`.

## Tech Stack

**Backend**

- Python and FastAPI
- LangChain and LangGraph
- Ollama with local LLM and embedding models
- Pydantic
- SQLite
- MCP
- UTCP
- A2A
- AG-UI Protocol

**Frontend**

- React 19
- Vite
- AG-UI HTTP client
- Plain CSS

## Project Structure

```text
app/
  agents/       Enquiry, product, follow-up, and quotation logic
  api/routers/  AG-UI, sales console, and delivery endpoints
  a2a/          Follow-up A2A server and client
  crm/          Lead scoring and SQLite persistence
  data/         Product catalogue, documents, and databases
  mcp/          MCP CRM server and client
  rag/          Document embeddings and retrieval
  schemas/      Pydantic request and response models
  tools/        Product and delivery tools
  llm.py        Ollama model configuration
  main.py       FastAPI application and lifecycle
  workflow.py   LangGraph sales workflow

frontend/
  src/          React dashboard and AG-UI integration

tests/
  test_enquiry_agent.py
  check_mcp_tools.py
```

## Prerequisites

- Python 3.11 or later
- Node.js and npm
- [Ollama](https://ollama.com/) running locally

Pull the configured models before starting the application:

```powershell
ollama pull llama3.2
ollama pull nomic-embed-text
```

Replace `llama3.2` below if you use a different Ollama chat model.

## Configuration

Create a `.env` file in the project root:

```dotenv
OLLAMA_MODEL=llama3.2
OLLAMA_EMBEDDING_MODEL=nomic-embed-text
OLLAMA_BASE_URL=http://localhost:11434
OLLAMA_NUM_CTX=2048

CRM_MCP_URL=http://127.0.0.1:8001/mcp
FOLLOWUP_A2A_URL=http://127.0.0.1:8002
DELIVERY_API_BASE_URL=http://127.0.0.1:8000
```

Do not commit real API keys or `.env` files.

## Installation

From the project root:

```powershell
py -m venv .venv
.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
pip install -r requirements.txt

cd frontend
npm install
npm run build
cd ..
```

The FastAPI application serves `frontend/dist` automatically when the React build is present.

## Run the Application

Start each service in a separate PowerShell terminal.

### Terminal 1 - Main API and React UI

```powershell
.venv\Scripts\Activate.ps1
uvicorn app.main:app --host 127.0.0.1 --port 8000 --reload
```

Open `http://127.0.0.1:8000`.

### Terminal 2 - CRM MCP server

```powershell
.venv\Scripts\Activate.ps1
python -m app.mcp.crm_server
```

### Terminal 3 - Follow-up A2A server

```powershell
.venv\Scripts\Activate.ps1
uvicorn app.a2a.followup_server:app --host 127.0.0.1 --port 8002
```

For frontend-only development:

```powershell
cd frontend
npm run dev
```

Vite serves the development UI at `http://localhost:5173` and proxies API requests to port `8000`.

## Running Tests

```powershell
.venv\Scripts\Activate.ps1
python -m unittest tests/test_enquiry_agent.py
python tests/check_mcp_tools.py
```

The enquiry tests cover missing quantities, delivery cities, product counts, and intent routing.

## Key API Endpoints

| Endpoint | Purpose |
|---|---|
| `POST /agui/run` | Runs or resumes the sales workflow |
| `POST /delivery/estimate` | Returns a mock delivery estimate |
| `GET /delivery/utcp` | Publishes the UTCP delivery tool manual |
| `GET /console/leads` | Lists CRM leads |
| `GET /console/followup-drafts` | Lists follow-up drafts |
| `PATCH /console/leads/{lead_id}/status` | Sets a lead outcome to `Won` or `Lost` |

## Data and Persistence

- `app/data/products.json` contains the active product catalogue.
- `app/data/company_docs/` contains Markdown policy documents used by RAG.
- `app/data/crm.sqlite3` stores leads and follow-up drafts.
- `app/data/workflow_checkpoints.sqlite` stores LangGraph workflow state.

The lead lifecycle is:

```text
New -> Approved -> Won
                  -> Lost

New -> Rejected
```

## Current Limitations

- Delivery is a mock UTCP service and is not connected to a courier.
- Follow-up drafts are saved but are not sent by email.
- Product and CRM data use local files or SQLite rather than external production systems.
- Ollama must be installed and running for LLM and RAG features.
