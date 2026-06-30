import logging

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from .api.attachments import router as attachments_router
from .api.auth import router as auth_router
from .api.chat import router as chat_router
from .api.db_search import router as db_search_router
from .api.mcp_research import router as mcp_research_router
from .api.research_digest import router as research_digest_router
from .api.rag import router as rag_router
from .api.sheet_query import router as sheet_query_router
from .api.tickets import router as tickets_router
from .api.tic_tac_toe import router as tic_tac_toe_router
from .core.config import settings
from .db.session import engine
from .models.user import Base
from .models import Attachment, PDFDocument, TicTacToeGame, Ticket  # noqa: F401 — imported so metadata includes tables

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

app = FastAPI(
    title=settings.APP_NAME,
    version="0.1.0",
    docs_url="/docs" if settings.ENVIRONMENT == "development" else None,
    redoc_url=None,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5173", "http://localhost:5174"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(auth_router, prefix="/api")
app.include_router(chat_router, prefix="/api")
app.include_router(attachments_router, prefix="/api")
app.include_router(rag_router, prefix="/api")
app.include_router(db_search_router, prefix="/api")
app.include_router(sheet_query_router, prefix="/api")
app.include_router(mcp_research_router, prefix="/api")
app.include_router(research_digest_router, prefix="/api")
app.include_router(tic_tac_toe_router, prefix="/api")
app.include_router(tickets_router, prefix="/api")


@app.on_event("startup")
async def startup_event():
    """Create database tables on startup."""
    try:
        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
        logger.info("Database tables initialized successfully")
    except Exception as e:
        logger.error(f"Failed to initialize database: {e}")


@app.get("/health", tags=["health"])
async def health_check() -> dict[str, str]:
    return {"status": "ok"}
