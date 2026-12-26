from __future__ import annotations

from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from backend.db import close_pool, get_conn, init_pool
from backend.routers import auth, community, reviews, works

ROOT_DIR = Path(__file__).resolve().parent.parent
FRONTEND_DIR = ROOT_DIR / "frontend"


@asynccontextmanager
async def lifespan(_app: FastAPI):
    init_pool()
    try:
        yield
    finally:
        close_pool()


app = FastAPI(
    title="新豆瓣（New Douban）API",
    description="基于 PostgreSQL 16 的影视图书评分与兴趣社区系统",
    version="1.0.0",
    lifespan=lifespan,
)

app.include_router(auth.router)
app.include_router(works.router)
app.include_router(reviews.router)
app.include_router(community.router)


@app.middleware("http")
async def disable_static_cache(request: Request, call_next):
    response = await call_next(request)
    if request.url.path == "/" or request.url.path.startswith("/static/"):
        response.headers["Cache-Control"] = "no-store"
    return response


@app.get("/api/health")
def health_check():
    with get_conn() as conn:
        row = conn.execute("SELECT current_database() AS db, version() AS pg_version").fetchone()
    return {"status": "ok", "database": row["db"], "pg_version": row["pg_version"]}


if FRONTEND_DIR.exists():
    app.mount("/static", StaticFiles(directory=str(FRONTEND_DIR)), name="static")


@app.get("/", include_in_schema=False)
def serve_index():
    return FileResponse(str(FRONTEND_DIR / "index.html"))
