import os
import asyncio
import logging
from contextlib import AsyncExitStack, asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

_env_file = Path(__file__).resolve().parents[2] / ".env"
if _env_file.exists():
    for _line in _env_file.read_text(encoding="utf-8").splitlines():
        _line = _line.strip()
        if not _line or _line.startswith("#") or "=" not in _line:
            continue
        _key, _, _value = _line.partition("=")
        os.environ.setdefault(_key.strip(), _value.strip().strip("'\""))

from backend.app.services.privacy.network import hospital_mode
if hospital_mode():
    os.environ["HF_HUB_OFFLINE"] = "1"
    class ClinicalAccessFilter(logging.Filter):
        def filter(self, record):
            return not (isinstance(record.args, tuple) and len(record.args) > 2 and
                        str(record.args[2]).startswith("/v1/"))
    logging.getLogger("uvicorn.access").addFilter(ClinicalAccessFilter())

from backend.app.api.auth_routes import router as auth_router
from backend.app.api.router import router
from backend.app.api.knowledge_routes import router as knowledge_router
from backend.app.api.publication_routes import router as publication_router
from backend.app.api.observatory_routes import router as observatory_router


@asynccontextmanager
async def lifespan(application):
    from backend.app.services.vision_worker import worker
    if os.getenv("XINFU_VISION_PRELOAD", "0") == "1":
        await asyncio.to_thread(worker.warmup)
    from backend.app.api.dependencies import runtime
    await asyncio.to_thread(runtime.services.phenotypes.resume)
    await asyncio.to_thread(runtime.clinical.mark_interrupted)
    async with AsyncExitStack() as stack:
        if gateway := getattr(application.state, "trial_gateway", None):
            await stack.enter_async_context(gateway.lifespan())
        yield
    from backend.app.services.knowledge.light_index import reader
    await asyncio.to_thread(reader.close)
    worker.close()


app = FastAPI(
    title="信肤 · Xinfu Clinical Agent",
    version="2.0.0",
    description="面向医生的多模态皮肤病辅助决策、医学证据检索与就诊归档",
    lifespan=lifespan,
)
if os.getenv("XINFU_TRIAL_ENABLED") == "1":
    from backend.app.trial.gateway import install_trial_gateway
    app.state.trial_gateway = install_trial_gateway(app)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://127.0.0.1:8501", "http://localhost:8501"],
    allow_origin_regex=r"^https?://(?:localhost|127\.0\.0\.1|\[::1\]|(?:10|192\.168|172\.(?:1[6-9]|2\d|3[01]))(?:\.\d+){2,3})(?::\d+)?$",
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)
@app.middleware("http")
async def clinical_headers(request, call_next):
    response = await call_next(request)
    response.headers["Referrer-Policy"] = "no-referrer"
    if hospital_mode():
        response.headers["Content-Security-Policy"] = ("default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
            "img-src 'self' data: blob:; font-src 'self'; connect-src 'self'; object-src 'none'; "
            "frame-ancestors 'self'; base-uri 'self'; form-action 'self'")
    if request.url.path.startswith(("/v1/", "/auth/")):
        streaming = "no-transform" in response.headers.get("Cache-Control", "")
        response.headers["Cache-Control"] = "no-store, no-transform" if streaming else "no-store"
    return response


app.include_router(auth_router)
app.include_router(router)
app.include_router(knowledge_router)
app.include_router(publication_router)
app.include_router(observatory_router)


@app.get("/health")
async def health() -> dict[str, str]:
    return {"status": "ok"}


from backend.app.web import mount_workspace

mount_workspace(app)
