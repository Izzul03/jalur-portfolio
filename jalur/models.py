"""OpenAPI response types. Nulls are intentional. No unconstrained analytical payload."""

from datetime import date
from typing import Generic, Literal, TypeVar

from pydantic import AwareDatetime, BaseModel, ConfigDict

T = TypeVar("T")
Status = Literal["READY", "RESTRICTED", "BLOCKED", "NO_DATA", "INSUFFICIENT_COMPARABILITY"]


class Model(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)


class Source(Model):
    dataset: str
    edition: str
    snapshot_id: str
    downloaded_at: AwareDatetime
    first_day: date
    last_day: date
    catalogue_as_of: str | None


class Dataset(Source):
    source_owner: str
    official_page: str
    licence: str
    licence_url: str
    source_url: str
    update_cadence: str
    catalogue_last_updated: str | None
    publication_instant: str


class Coverage(Model):
    start: date
    end: date
    calendar_days: int
    reported_days: int
    reported_percent: float
    eligible_days: int | None = None
    eligible_percent: float | None = None
    comparable_days: int | None = None


class Meta(Model):
    status: Status
    version: str
    snapshot_utc: AwareDatetime
    data_as_of: date
    sources: list[Source]
    unit: str
    scope: str
    coverage: list[Coverage]
    warnings: list[str]
    both_strict_trip_percent: float | None = None
    strict_station_percent: float | None = None
    total_items: int
    offset: int
    limit: int


class Response(Model, Generic[T]):
    meta: Meta
    data: list[T]


class Error(Model):
    status: Literal["INVALID_ARGUMENT", "BLOCKED", "UNAVAILABLE", "NOT_FOUND", "METHOD_NOT_ALLOWED"]
    detail: str
    version: str | None = None
    snapshot_utc: AwareDatetime | None = None
    data_as_of: date | None = None
    warnings: list[str] = []


class Health(Model):
    status: Literal["READY"]
    version: str
    gate1: Literal["FAIL"]
    read_only: bool
    snapshot_utc: AwareDatetime
    data_as_of: date


class Period(Model):
    calendar_days: int
    reported_days: int
    eligible_days: int
    comparable_days: int
    null_days: int
    zero_days: int


class Service(Period):
    service_id: str
    first_reported: date
    last_reported: date
    first_usable: date
    last_usable: date
    cadence: str
    vintage: str
    snapshot_id: str


class Month(Period):
    service_id: str
    month_start: date
    reported_percent: float
    eligible_percent: float


class Day(Model):
    service_id: str
    day: date
    trips: int | None
    eligible: bool
    comparable: bool
    regime: str


class Change(Model):
    service_id: str
    a_trips: int
    b_trips: int
    difference_trips: int
    change_percent: float


class Edition(Model):
    edition: int
    first_day: date
    last_day: date
    ordinary_rows: int
    ordinary_pairs: int
    origins: int
    destinations: int
    pyl_origins: int
    pyl_destinations: int
    sa_pairs: int
    sa_regime: str
    pyl_asymmetric: bool
    both_strict_trip_percent: float | None


class Pair(Model):
    origin: str
    destination: str
    reported_days: int
    reported_percent: float


class Journey(Model):
    origin: str
    destination: str
    day: date
    edition: int
    published_trips: int
    regime: str
    review_hold: bool


class Point(Model):
    stop_id: str
    latitude: float
    longitude: float
    route_ids: str


class Station(Model):
    station_id: str
    station_name: str
    as_origin: bool
    as_destination: bool
    confidence: Literal["strict", "candidate", "ambiguous", "literal_review", "unmatched"]
    evidence: str
    candidate_ids: list[str]
    historical: Literal[False]
    snapshot_point: Point | None


class Issue(Model):
    id: str
    severity: str
    scope: str
    quantity: int
    unit: str
    evidence: str
    disposition: str


class Metric(Model):
    id: str
    definition: str
    source: str
    unit: str
    denominator: str
    grain: str
    allowed_aggregations: list[str]
    coverage_requirement: str
    caveats: str
    disallowed_interpretations: list[str]


class Matched(Model):
    service_id: str
    peer: str
    day: date
    service_trips: int
    peer_trips: int
