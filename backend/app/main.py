from __future__ import annotations

import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from uuid import uuid4

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy.exc import DBAPIError, IntegrityError
from starlette.exceptions import HTTPException
from starlette.middleware.base import RequestResponseEndpoint
from starlette.responses import Response

from app.api import auth, binaries, feedback, ingestion, notifications, projects
from app.api.errors import http_error
from app.config import settings
from app.database import init_db
from app.landing import router as landing_router
from app.libs.errors import AppError, ErrorCode
from app.libs.reliability import transient


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    init_db()
    yield


app = FastAPI(
    title="BuildShare API",
    description="APK distribution platform",
    version="1.0.0",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.CORS_ORIGINS,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.middleware("http")
async def request_id(request: Request, call_next: RequestResponseEndpoint) -> Response:
    request.state.request_id = uuid4().hex
    response = await call_next(request)
    response.headers["X-Request-ID"] = request.state.request_id
    return response


@app.exception_handler(HTTPException)
@app.exception_handler(RequestValidationError)
@app.exception_handler(IntegrityError)
@app.exception_handler(DBAPIError)
@app.exception_handler(AppError)
@app.exception_handler(Exception)
async def api_error(request: Request, exc: Exception) -> JSONResponse:
    ref = request.state.request_id
    if isinstance(exc, AppError):
        exc = http_error(exc)
    fields: dict = {}
    detail: dict
    if isinstance(exc, HTTPException):
        status = exc.status_code
        detail = exc.detail if isinstance(exc.detail, dict) else {"message": exc.detail}
        code = detail.get("code", f"http_{status}")
        message = detail.get("message", "Request failed.")
        fields = detail.get("fields", {})
    elif isinstance(exc, RequestValidationError):
        fields = {str(e["loc"][-1]): e["msg"] for e in exc.errors() if e["loc"]}
        status, code, message = (
            422,
            ErrorCode.VALIDATION_ERROR,
            next(iter(fields.values()), "Invalid input."),
        )
    elif isinstance(exc, IntegrityError):
        status, code, message = (
            409,
            ErrorCode.UNIQUE_CONSTRAINT_VIOLATED,
            "Data conflict. Refresh and try again.",
        )
    elif transient(exc):
        status, code, message = (
            503,
            ErrorCode.UNAVAILABLE,
            "Service temporarily unavailable. Try again.",
        )
    else:
        status, code, message = (
            500,
            ErrorCode.INTERNAL,
            "Unexpected error. Contact support with the request ID.",
        )
    if status >= 500:
        logging.error("Request %s failed: %s", ref, type(exc).__name__)
    detail = dict(
        code=code,
        message=message,
        fields=fields,
        request_id=ref,
        retryable=status in (429, 502, 503, 504),
    )
    return JSONResponse(
        status_code=status,
        content={"detail": detail},
        headers={
            **((exc.headers or {}) if isinstance(exc, HTTPException) else {}),
            "X-Request-ID": ref,
        },
    )


app.mount("/static", StaticFiles(directory="app/static"), name="static")
app.include_router(landing_router)
app.include_router(auth.router)
app.include_router(projects.router)
app.include_router(binaries.router)
app.include_router(ingestion.router)
app.include_router(feedback.router)
app.include_router(notifications.router)


@app.get("/api/")
async def root() -> dict[str, str]:
    return {"message": "BuildShare API", "version": "1.0.0"}
