from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles

from app.api import datasets, health, logs, templates
from app.db import init_db
from app.ui.routes import router as ui_router


@asynccontextmanager
async def lifespan(_app: FastAPI):
    init_db()
    yield


app = FastAPI(
    title="PromptLayer Self-Hosted Rescue",
    version="1.0.0",
    lifespan=lifespan,
)

app.include_router(health.router)
app.include_router(templates.router)
app.include_router(logs.router)
app.include_router(datasets.router)
app.include_router(ui_router)

static_dir = Path(__file__).parent / "ui" / "static"
app.mount("/static", StaticFiles(directory=str(static_dir)), name="static")
