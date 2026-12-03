from contextlib import asynccontextmanager
from pathlib import Path
from fastapi import FastAPI

from fastapi.staticfiles import StaticFiles

from langgraph.checkpoint.sqlite.aio import AsyncSqliteSaver

from app.workflow import build_sales_graph
from app.api.routers import delivery, agui, console

@asynccontextmanager
async def lifespan(app: FastAPI):

    checkpoint_path = (
        Path(__file__).resolve().parent
        / "data"
        / "workflow_checkpoints.sqlite"
    )

    checkpoint_path.parent.mkdir(
        parents=True,
        exist_ok=True,
    )

    # AsyncSqliteSaver opens the workflow checkpoint database and provides persistent state storage while the application is running.
    async with AsyncSqliteSaver.from_conn_string(str(checkpoint_path)) as checkpointer:
       
        app.state.sales_graph = build_sales_graph(checkpointer)

        yield

        #shutdown.
        app.state.sales_graph = None


app = FastAPI(lifespan=lifespan)

app.include_router(delivery.router)
app.include_router(agui.router)
app.include_router(console.router)


# Serve the built React application when available.
frontend_dist = (
    Path(__file__).resolve().parents[1]
    / "frontend"
    / "dist"
)

if frontend_dist.is_dir():
    app.mount(
        "/",
        StaticFiles(
            directory=str(frontend_dist),
            html=True,
        ),
        name="frontend",
    )