"""Local, versioned retrieval only. No interactive UI or arbitrary query route."""

import os
import inspect
import re
from contextlib import asynccontextmanager
from datetime import date
from typing import Annotated, Literal

import duckdb
from fastapi import Depends, FastAPI, Path, Query, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.trustedhost import TrustedHostMiddleware
from fastapi.responses import JSONResponse
from pydantic import BeforeValidator
from starlette.exceptions import HTTPException

from .integrity import OUT, SCHEMA, IntegrityError
from .models import (
    Change,
    Dataset,
    Day,
    Edition,
    Error,
    Health,
    Issue,
    Journey,
    Matched,
    Metric,
    Month,
    Pair,
    Response,
    Service,
    Station,
)
from .repository import GENERAL, Blocked, Invalid, Repository, rows

PREFIX = "/api/v1"
BLOCKS = {
    "national-total": "Only individual headline services are available.",
    "od/matrix": "The published pairs do not cover the complete network.",
    "od/rankings": "Direction support is asymmetric.",
    "od/controls": "A0 controls are reserved for reconciliation.",
    "od/self": "Self-trip purpose is unknown.",
    "rankings": "Whole-network rankings are blocked.",
    "maps/history": "Station effective dates are unknown.",
    "maps": "Only strict station IDs may expose snapshot coordinates.",
    "forecast": "Release vintages are unavailable. Forecasting is outside the approved scope.",
    "forecasts": "Forecasting is blocked.",
    "routes": "No paths or interchange sequences can be inferred.",
    "occupancy": "Neither demand on a train nor capacity is observed.",
    "congestion": "Crowding cannot be inferred from OD records.",
    "capacity": "Train capacity is unavailable.",
}


def civil(value):
    if not isinstance(value, str) or not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", value):
        raise ValueError("Expected YYYY-MM-DD")
    return date.fromisoformat(value)


def unsigned(value):
    if not re.fullmatch(r"[0-9]{1,4}", str(value)):
        raise ValueError("Expected unsigned integer")
    return int(value)


Civil = Annotated[
    date, BeforeValidator(civil), Query(description="Inclusive civil date YYYY-MM-DD")
]
ServiceID = Annotated[str, Path(pattern=r"^[a-z][a-z0-9_]{0,47}$")]
StationID = Annotated[str, Query(pattern=r"^[A-Z]{1,3}[0-9]{1,2}$")]
Limit = Annotated[int, BeforeValidator(unsigned), Query(ge=1, le=100)]
Offset = Annotated[int, BeforeValidator(unsigned), Query(ge=0, le=9999)]


def validate_query(request: Request):
    # Every route declares its query parameters explicitly. Reject ignored keys and overrides.
    names = set(inspect.signature(request.scope["endpoint"]).parameters) - set(request.path_params)
    q = request.query_params
    if set(q) - names or len(q.multi_items()) != len(q):
        raise Invalid("Unexpected or repeated query parameter.")


def create_app(out=OUT):
    @asynccontextmanager
    async def lifespan(app):
        app.state.repo = Repository(out)
        try:
            yield
        finally:
            app.state.repo.close()

    app = FastAPI(
        title="JALUR · local ridership evidence",
        version=SCHEMA,
        description="Individual service timelines and published ordinary OD samples. Gate 1 remains FAIL. Civil dates are inclusive. NO_DATA and INSUFFICIENT_COMPARABILITY carry no fabricated measurements.",
        lifespan=lifespan,
        docs_url=None,
        redoc_url=None,
        redirect_slashes=False,
        dependencies=[Depends(validate_query)],
        responses={
            403: {"model": Error, "description": "Capability held by scope"},
            422: {"model": Error, "description": "Invalid ID, range or query"},
            503: {"model": Error, "description": "Snapshot unavailable"},
        },
    )
    app.add_middleware(
        CORSMiddleware,
        allow_origins=["http://localhost:8764", "http://127.0.0.1:8764"],
        allow_methods=["GET"],
        allow_credentials=False,
    )
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=["127.0.0.1", "localhost"] + ([os.environ["RENDER_EXTERNAL_HOSTNAME"]] if os.environ.get("RENDER_EXTERNAL_HOSTNAME") else []))

    def repo():
        return app.state.repo

    def problem(code, status, detail):
        r = repo()
        payload = Error(
            status=status,
            detail=detail,
            version=r.version,
            snapshot_utc=r.snapshot,
            data_as_of=r.last,
            warnings=GENERAL,
        )
        return JSONResponse(status_code=code, content=payload.model_dump(mode="json"))

    @app.exception_handler(Invalid)
    @app.exception_handler(RequestValidationError)
    async def invalid(request, exc):
        if isinstance(exc, Invalid):
            reason = str(exc)
        else:
            fields = sorted({str(e["loc"][-1]) for e in exc.errors() if e["loc"]})
            reason = "Invalid or missing argument(s) " + ", ".join(fields)
        return problem(422, "INVALID_ARGUMENT", reason)

    @app.exception_handler(Blocked)
    async def blocked(request, exc):
        return problem(403, "BLOCKED", str(exc))

    @app.exception_handler(HTTPException)
    async def other(request, exc):
        if exc.status_code == 405:
            return problem(405, "METHOD_NOT_ALLOWED", "GET only.")
        return problem(404, "NOT_FOUND", "Unknown endpoint.")

    @app.exception_handler(IntegrityError)
    @app.exception_handler(duckdb.Error)
    async def offline(request, exc):
        return JSONResponse(
            status_code=503,
            content=Error(
                status="UNAVAILABLE",
                detail="Local evidence unavailable. Verify the build and restart.",
            ).model_dump(mode="json"),
        )

    @app.get("/health")
    def health() -> Health:
        r = repo()
        with r.cursor() as c:
            ro = c.execute("SELECT current_setting('access_mode')").fetchone()[0] == "read_only"
        return Health(
            status="READY",
            gate1="FAIL",
            version=r.version,
            snapshot_utc=r.snapshot,
            read_only=ro,
            data_as_of=r.last,
        )

    @app.get(PREFIX + "/datasets")
    def datasets() -> Response[Dataset]:
        r = repo()
        r.verify()
        return r.result(
            r.datasets, "Verified files only. GTFS dates are scheduled coverage.", "source files"
        )

    @app.get(PREFIX + "/services")
    def services() -> Response[Service]:
        r = repo()
        with r.cursor() as c:
            return r.result(
                rows(c, "FROM services ORDER BY service_id"),
                "Individual headline services",
                "days",
                ("ridership_headline",),
            )

    @app.get(PREFIX + "/services/{service_id}/coverage")
    def monthly(service_id: ServiceID) -> Response[Month]:
        r = repo()
        with r.cursor() as c:
            return r.monthly(c, service_id)

    @app.get(PREFIX + "/services/{service_id}/ridership")
    def history(service_id: ServiceID, start: Civil, end: Civil) -> Response[Day]:
        """Up to 3,660 civil days. Preserve reported zeros, nulls and eligibility."""
        r = repo()
        with r.cursor() as c:
            return r.history(c, service_id, start, end)

    @app.get(PREFIX + "/services/{service_id}/compare")
    def compare(
        service_id: ServiceID,
        period_a_start: Civil,
        period_a_end: Civil,
        period_b_start: Civil,
        period_b_end: Civil,
    ) -> Response[Change]:
        """A precedes B. Each window is at most 3,660 days. Require full comparable coverage and matched weekday counts."""
        r = repo()
        with r.cursor() as c:
            return r.compare(
                c, service_id, period_a_start, period_a_end, period_b_start, period_b_end
            )

    @app.get(PREFIX + "/services/{service_id}/matched")
    def matched(
        service_id: ServiceID,
        peer: Annotated[str, Query(pattern=r"^[a-z][a-z0-9_]{0,47}$")],
        start: Civil,
        end: Civil,
    ) -> Response[Matched]:
        """Two Rapid KL rail services side by side over one complete, stable window of up to 3,660 days."""
        r = repo()
        with r.cursor() as c:
            return r.matched(c, service_id, peer, start, end)

    @app.get(PREFIX + "/od/coverage")
    def editions() -> Response[Edition]:
        r = repo()
        with r.cursor() as c:
            return r.editions(c)

    @app.get(PREFIX + "/od/pairs")
    def pairs(
        origin: StationID, destination: StationID, start: Civil, end: Civil
    ) -> Response[Journey]:
        """One directed pair, at most 366 days. Unknown support is never filled with zero."""
        r = repo()
        with r.cursor() as c:
            return r.journeys(c, origin, destination, start, end)

    @app.get(PREFIX + "/od/explore")
    def explore(
        side: Literal["origin", "destination"],
        station_id: StationID,
        start: Civil,
        end: Civil,
        limit: Limit = 25,
        offset: Offset = 0,
    ) -> Response[Pair]:
        """Published pair support for one endpoint over up to 1,461 days. Lexical order only."""
        r = repo()
        with r.cursor() as c:
            return r.explore(c, side, station_id, start, end, offset, limit)

    @app.get(PREFIX + "/stations")
    def stations(
        station_id: Annotated[str | None, Query(pattern=r"^[A-Z]{1,3}[0-9]{1,2}$")] = None,
        limit: Limit = 25,
        offset: Offset = 0,
    ) -> Response[Station]:
        """Filter by OD ID. Candidate IDs are evidence only. No non-strict coordinates."""
        r = repo()
        with r.cursor() as c:
            return r.stations(c, station_id, offset, limit)

    @app.get(PREFIX + "/quality")
    def quality() -> Response[Issue]:
        r = repo()
        with r.cursor() as c:
            return r.result(
                rows(c, "FROM quality ORDER BY id"),
                "Gate 1 exception inventory",
                "issue-specific counts",
            )

    @app.get(PREFIX + "/metrics")
    def metrics() -> Response[Metric]:
        r = repo()
        with r.cursor() as c:
            return r.result(rows(c, "FROM metrics ORDER BY id"), "Metric contracts", "definitions")

    @app.get(PREFIX + "/restrictions/{capability:path}", response_model=Error, status_code=403)
    def restriction(capability: str):
        """Requests for blocked capabilities return HTTP 403. Unknown names return HTTP 404."""
        if capability not in BLOCKS:
            raise HTTPException(404)
        raise Blocked(BLOCKS[capability])

    # Also guard obvious direct paths. No wildcard SQL or computation dispatch.
    for name in BLOCKS:

        def guard(reason):
            def denied():
                raise Blocked(reason)

            return denied

        app.add_api_route(
            PREFIX + "/" + name,
            guard(BLOCKS[name]),
            methods=["GET"],
            status_code=403,
            response_model=Error,
            include_in_schema=False,
        )
    return app


app = create_app()
