from collections.abc import Awaitable, Callable
from time import monotonic
from uuid import uuid4

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, Response
from opentelemetry.trace import SpanKind
from orbit.config import get_settings
from orbit.readiness import check_dependencies
from orbit.telemetry import api_count, api_duration, carrier, configure, span
from starlette.exceptions import HTTPException

from apps.api.asset_exports import router as asset_exports_router
from apps.api.experiments import router as experiments_router
from apps.api.generation import router as generation_router
from apps.api.journey import router as journey_router
from apps.api.landing import router as landing_router
from apps.api.retrieval import router as retrieval_router
from apps.api.review import router as review_router
from apps.api.workflow import router as workflow_router
from apps.api.workspace import router as workspace_router

configure("api")
app = FastAPI(title="Orbit API", version="0.1.0")


@app.middleware("http")
async def trace_requests(
    request: Request, call_next: Callable[[Request], Awaitable[Response]]
) -> Response:
    request.state.trace_id = str(uuid4())
    started = monotonic()
    with span("orbit.http", parent={}, kind=SpanKind.SERVER) as current:
        response = await call_next(request)
        route = getattr(request.scope.get("route"), "path", "unmatched")
        attributes = {"route": route, "method": request.method, "status": response.status_code}
        current.set_attributes(attributes)
        api_count.add(1, attributes)
        api_duration.record(monotonic() - started, attributes)
        response.headers["X-Trace-ID"] = request.state.trace_id
        if value := carrier().get("traceparent"):
            response.headers["Traceparent"] = value
        return response


@app.exception_handler(RequestValidationError)
async def validation_error(request: Request, exc: RequestValidationError) -> JSONResponse:
    return JSONResponse(
        status_code=422,
        content={
            "code": "VALIDATION_ERROR",
            "message": "Request validation failed",
            "trace_id": request.state.trace_id,
        },
    )


@app.exception_handler(HTTPException)
async def request_error(request: Request, exc: HTTPException) -> JSONResponse:
    return JSONResponse(
        status_code=exc.status_code,
        headers=exc.headers,
        content={
            "code": f"HTTP_{exc.status_code}",
            "message": exc.detail,
            "trace_id": request.state.trace_id,
        },
    )


@app.get("/api/v1/health")
def health() -> dict[str, object]:
    settings = get_settings()
    return {
        "status": "ok",
        "simulation_mode": settings.simulation_mode,
        "model_provider": settings.model_provider,
    }


@app.get("/api/v1/ready")
async def ready(request: Request) -> JSONResponse:
    checks = await check_dependencies(get_settings())
    is_ready = all(check["status"] == "ok" for check in checks.values())
    return JSONResponse(
        status_code=200 if is_ready else 503,
        content={
            "status": "ready" if is_ready else "unavailable",
            "checks": checks,
            **(
                {}
                if is_ready
                else {
                    "code": "DEPENDENCY_UNAVAILABLE",
                    "message": "Required local services are unavailable",
                    "trace_id": request.state.trace_id,
                }
            ),
        },
    )


app.include_router(workspace_router)
app.include_router(generation_router)
app.include_router(review_router)
app.include_router(workflow_router)
app.include_router(landing_router)
app.include_router(experiments_router)
app.include_router(journey_router)
app.include_router(retrieval_router)
app.include_router(asset_exports_router)
