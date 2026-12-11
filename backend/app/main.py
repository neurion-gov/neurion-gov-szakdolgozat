from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.api.analyses import router as analyses_router
from app.api.case_evidence import router as case_evidence_router
from app.api.case_evidence_ai_review import router as case_evidence_ai_review_router
from app.api.case_evidence_review import router as case_evidence_review_router
from app.api.case_package_search import router as case_package_search_router
from app.api.case_packages import router as case_packages_router
from app.api.documents import router as documents_router
from app.api.evidence import router as evidence_router
from app.api.evidence_sessions import router as evidence_sessions_router
from app.api.health import router as health_router
from app.api.openai_cli_replay import router as openai_cli_replay_router
from app.api.retrieval import router as retrieval_router
from app.core.config import get_settings
from app.services.case_packages import CasePackageError

settings = get_settings()

app = FastAPI(
    title="Neurion Gov API",
    version="0.1.0",
    description="Minimal API foundation for the Neurion Gov research prototype.",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_allowed_origins,
    allow_credentials=False,
    allow_methods=["GET", "POST", "PATCH", "DELETE", "OPTIONS"],
    allow_headers=["*"],
)

app.include_router(health_router)
app.include_router(documents_router)
app.include_router(analyses_router)
app.include_router(retrieval_router)
app.include_router(evidence_router)
app.include_router(evidence_sessions_router)
app.include_router(case_packages_router)
app.include_router(case_package_search_router)
app.include_router(case_evidence_router)
app.include_router(case_evidence_ai_review_router)
app.include_router(case_evidence_review_router)
app.include_router(openai_cli_replay_router)


@app.exception_handler(CasePackageError)
def case_package_error(_request: Request, exc: CasePackageError):
    return JSONResponse(status_code=exc.status_code, content={"detail": exc.message})
