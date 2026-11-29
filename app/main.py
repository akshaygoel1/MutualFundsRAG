"""FastAPI application entry point."""

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.api import router as api_router
from app.trace import new_request_id
from config.settings import APP_VERSION

app = FastAPI(
    title="Groww Mutual Fund FAQ",
    version=APP_VERSION,
    description="Facts-only answers from five official Groww pages. No investment advice.",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "http://localhost:5173",
        "http://127.0.0.1:5173",
    ],
    allow_methods=["GET", "POST"],
    allow_headers=["Content-Type"],
)

app.include_router(api_router)


@app.exception_handler(Exception)
async def unhandled_exception(request: Request, exc: Exception) -> JSONResponse:
    """Return a generic body with a correlation id; never a stack trace or input."""
    request_id = new_request_id()
    print(f"[api] internal_error request_id={request_id} type={type(exc).__name__}")
    return JSONResponse(
        status_code=500,
        content={
            "detail": "An internal error occurred. Please try again.",
            "request_id": request_id,
        },
    )
