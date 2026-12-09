from contextlib import asynccontextmanager

from fastapi import FastAPI
from pathlib import Path

from fastapi.responses import FileResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles

from app.db import init_db
from app.errors import install_handlers
from app.routers import counters, queues, tickets


@asynccontextmanager
async def lifespan(_: FastAPI):
    init_db()
    yield


app = FastAPI(
    title="QueueLess",
    description="Digital queue management: unique tokens, counters, and live wait-time estimates.",
    version="1.0.0",
    lifespan=lifespan,
)
install_handlers(app)
app.include_router(queues.router)
app.include_router(counters.router)
app.include_router(tickets.router)


STATIC_DIR = Path(__file__).parent / "static"
app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")


@app.get("/", include_in_schema=False)
def root():
    return RedirectResponse("/ui")


@app.get("/ui", include_in_schema=False)
def ui():
    return FileResponse(STATIC_DIR / "index.html")


@app.get("/health", summary="Health check", tags=["meta"])
def health():
    return {"status": "ok"}
