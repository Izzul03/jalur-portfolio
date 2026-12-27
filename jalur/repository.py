"""Read-only queries and metric policy. No request value becomes SQL text."""

from contextlib import contextmanager
from datetime import UTC
from threading import BoundedSemaphore

from .integrity import OUT, IntegrityError, check, connect, load, stamp
from .models import Source
from .transform import OD
from .validation import rows

H = "ridership_headline"
G = "Prasarana rapid-rail-kl"
GENERAL = [
    "Gate 1 full scope failed. Latest captured releases only. Publication history unavailable."
]
HEAD_WARN = [
    "Trips per service only. Missing cells and post-exit or pre-opening zeros cannot measure demand."
]
OD_WARN = [
    "Published ordinary OD sample only. A0 and self excluded. No network totals, rankings or route inference.",
    "Only PYL03 and PYL04 appear as PYL destinations. Absent pairs are unknown.",
    "Shah Alam has pre-opening zeros, no 2025 records and sparse 2026 support. Hold SA interpretation.",
]
GEO_WARN = [
    "Only strict matches have coordinates. The feed is snapshot-only. No historical mapping or interchange merging."
]


class Invalid(ValueError):
    pass


class Blocked(Exception):
    pass


def percent(n, d):
    return round(100 * n / d, 6) if d is not None and d > 0 and n is not None else None


def span(start, end, maximum):
    days = (end - start).days + 1
    if not 1 <= days <= maximum:
        raise Invalid(f"Expected an ordered window of 1 to {maximum} calendar days.")
    return days


def coverage(start, end, reported, eligible=None, comparable=None):
    days = (end - start).days + 1
    return dict(
        start=start,
        end=end,
        calendar_days=days,
        reported_days=reported,
        reported_percent=percent(reported, days),
        eligible_days=eligible,
        eligible_percent=percent(eligible, days),
        comparable_days=comparable,
    )


def comparison(a, b):
    """Compare two complete, disjoint, equal weekday mixes inside one service regime."""
    if a["reported_days"] == 0 or b["reported_days"] == 0:
        return "NO_DATA", "No published observations in at least one period."
    if a["end"] >= b["start"] or a["calendar_days"] != b["calendar_days"]:
        return "INSUFFICIENT_COMPARABILITY", "A must precede B with equal calendar lengths."
    if a["calendar_days"] % 7 and a["start"].weekday() != b["start"].weekday():
        return "INSUFFICIENT_COMPARABILITY", "Weekday mixes differ."
    if (
        any(x["calendar_days"] != x["comparable_days"] or len(x["regimes"]) != 1 for x in (a, b))
        or a["regimes"] != b["regimes"]
    ):
        return "INSUFFICIENT_COMPARABILITY", "Missing or held days, or service regimes differ."
    if not a["total"] or b["total"] is None:
        return "INSUFFICIENT_COMPARABILITY", "Baseline is zero or a sum is unavailable."
    return "READY", "Matched weekday mix. Holidays and disruptions are not adjusted."


class Repository:
    def __init__(self, out=OUT):
        path, self.manifest, self.stamps = load(out)
        self.db = connect(path)
        self.slots = BoundedSemaphore(1)
        self.version = self.manifest["version"]
        check(
            self.db.execute("select current_setting('access_mode')").fetchone() == ("read_only",),
            "Write access",
        )
        self.datasets = rows(self.db, "FROM sources ORDER BY dataset,edition")
        for r in self.datasets:
            r["downloaded_at"] = r["downloaded_at"].astimezone(UTC)
        self.sources = [
            Source.model_validate({k: r[k] for k in Source.model_fields}) for r in self.datasets
        ]
        self.snapshot = max(x.downloaded_at for x in self.sources)
        self.last = max(x.last_day for x in self.sources if x.dataset != G)
        self.services = {
            r[0] for r in self.db.execute("SELECT service_id FROM services").fetchall()
        }
        self.labels = dict(self.db.execute("SELECT station_id,od_label FROM stations").fetchall())

    def close(self):
        self.db.close()

    def verify(self):
        try:
            check(
                all(stamp(path) == sig for path, sig in self.stamps.items()),
                "Input or selection changed",
            )
        except OSError as exc:
            raise IntegrityError("Missing input") from exc

    @contextmanager
    def cursor(self):
        with self.slots:
            self.verify()
            c = self.db.cursor()
            try:
                yield c
                self.verify()
            finally:
                c.close()

    def result(
        self,
        data,
        scope,
        unit,
        families=(H, OD, G),
        status="RESTRICTED",
        windows=None,
        warnings=(),
        offset=0,
        limit=None,
        total=None,
        **extra,
    ):
        sources = [s for s in self.sources if s.dataset in families]
        last = max(s.last_day for s in sources if s.dataset != G)
        notes = GENERAL.copy()
        for k, msg in [(H, HEAD_WARN), (OD, OD_WARN), (G, GEO_WARN)]:
            if k in families:
                notes += msg
        return {
            "meta": dict(
                status=status,
                version=self.version,
                snapshot_utc=max(s.downloaded_at for s in sources),
                data_as_of=last,
                sources=sources,
                unit=unit,
                scope=scope,
                coverage=windows or [],
                warnings=notes + list(warnings),
                total_items=len(data) if total is None else total,
                offset=offset,
                limit=limit or len(data),
                **extra,
            ),
            "data": data,
        }

    def service(self, key):
        if key in ("all", "national", "total"):
            raise Blocked("A combined service total is not approved.")
        if key not in self.services:
            raise Invalid("Unknown service ID.")

    def station(self, key):
        if key == "A0":
            raise Blocked("A0 is a reconciliation control.")
        if key not in self.labels:
            raise Invalid("Unknown station ID.")
        return self.labels[key]

    def monthly(self, c, key):
        self.service(key)
        data = rows(c, "FROM service_months WHERE service_id=? ORDER BY month_start", [key])
        for m in data:
            for k in ("reported", "eligible"):
                m[k + "_percent"] = percent(m[k + "_days"], m["calendar_days"])
        return self.result(data, "Service-month coverage", "days and percent", (H,))

    def window(self, c, key, start, end):
        span(start, end, 3660)
        r = rows(
            c,
            """SELECT count(trips) AS reports,count(*) FILTER(eligible) AS valid,
            count(*) FILTER(comparable) AS matched, list(DISTINCT regime ORDER BY regime) AS regimes,
            sum(trips) FILTER(comparable) AS total FROM headline WHERE service_id=? AND day BETWEEN ? AND ?""",
            [key, start, end],
        )[0]
        return coverage(start, end, r["reports"], r["valid"], r["matched"]), r

    def history(self, c, key, start, end):
        self.service(key)
        cov, r = self.window(c, key, start, end)
        data = rows(
            c,
            """SELECT service_id,day,trips,eligible,comparable,regime FROM headline
            WHERE service_id=? AND day BETWEEN ? AND ? ORDER BY day""",
            [key, start, end],
        )
        status = "NO_DATA" if not cov["reported_days"] else "RESTRICTED"
        if cov["comparable_days"] == cov["calendar_days"] and len(r["regimes"]) == 1:
            status = "READY"
        return self.result(
            data,
            "Individual published service-days",
            "trips",
            (H,),
            status,
            [cov],
            ["Outside-file days have no rows. In-file nulls and held values are retained."],
        )

    def compare(self, c, key, a_start, a_end, b_start, b_end):
        self.service(key)
        a, ra = self.window(c, key, a_start, a_end)
        b, rb = self.window(c, key, b_start, b_end)
        status, reason = comparison({**a, **ra}, {**b, **rb})
        data = []
        if status == "READY":
            change = rb["total"] - ra["total"]
            data.append(
                dict(
                    service_id=key,
                    a_trips=ra["total"],
                    b_trips=rb["total"],
                    difference_trips=change,
                    change_percent=percent(change, ra["total"]),
                )
            )
        return self.result(
            data, "B versus A for one service", "trips and percent", (H,), status, [a, b], [reason]
        )

    def editions(self, c):
        data = rows(c, "FROM od_editions ORDER BY edition")
        top = sum(r["strict_weight"] for r in data)
        bottom = sum(r["sample_weight"] for r in data)
        for r in data:
            r["both_strict_trip_percent"] = percent(r.pop("strict_weight"), r.pop("sample_weight"))
        return self.result(
            data,
            "Published ordinary OD sample support by edition",
            "records, codes and percent",
            (OD, G),
            both_strict_trip_percent=percent(top, bottom),
            warnings=[
                "Both endpoints strict, weighted by published ordinary trips before regime exclusions."
            ],
        )

    def journeys(self, c, origin, destination, start, end):
        span(start, end, 366)
        a, b = self.station(origin), self.station(destination)
        if a == b:
            raise Blocked("Same-station records are quarantined.")
        data = rows(
            c,
            """SELECT origin_id AS origin,destination_id AS destination,day,edition,
                   trips AS published_trips,regime,regime<>'PUBLISHED' AS review_hold
                   FROM od_ordinary WHERE edition BETWEEN ? AND ? AND origin=? AND destination=?
                   AND day BETWEEN ? AND ? ORDER BY day""",
            [start.year, end.year, a, b, start, end],
        )
        notes = [
            "Coverage is pair-day presence only. A recorded zero does not establish operation."
        ]
        if any(r["review_hold"] for r in data):
            notes.append(
                "Flagged records are for source review only. Exclude them from demand comparisons."
            )
        return self.result(
            data,
            "Published ordinary OD sample",
            "trips",
            (OD,),
            "RESTRICTED" if data else "NO_DATA",
            [coverage(start, end, len(data))],
            notes,
        )

    def explore(self, c, side, station_id, start, end, offset, limit):
        self.station(station_id)
        days = span(start, end, 1461)
        # Build enforces one calendar-complete span for every edition pair.
        data = rows(
            c,
            """WITH matches AS (
           SELECT origin_id AS origin,destination_id AS destination,
             sum(date_diff('day',greatest(first_day,?),least(last_day,?))+1)::INTEGER AS reported_days
           FROM pair_support WHERE first_day<=? AND last_day>=? AND
             ((?='origin' AND origin_id=?) OR (?='destination' AND destination_id=?))
           GROUP BY origin_id,destination_id)
           SELECT * FROM matches ORDER BY origin,destination""",
            [start, end, end, start, side, station_id, side, station_id],
        )
        for r in data:
            r["reported_percent"] = percent(r["reported_days"], days)
        covered = c.execute(
            """SELECT coalesce(sum(date_diff('day',greatest(first_day,?),least(last_day,?))+1),0)
             FROM (SELECT DISTINCT edition,first_day,last_day FROM pair_support WHERE first_day<=? AND last_day>=?
             AND ((?='origin' AND origin_id=?) OR (?='destination' AND destination_id=?)))""",
            [start, end, end, start, side, station_id, side, station_id],
        ).fetchone()[0]
        return self.result(
            data[offset : offset + limit],
            "Pair presence by " + side + " for " + station_id,
            "days and percent",
            (OD,),
            "RESTRICTED" if data else "NO_DATA",
            [coverage(start, end, covered)],
            [
                "Window coverage is days with at least one reported counterpart. Each row has its own day coverage."
            ],
            offset,
            limit,
            len(data),
        )

    def stations(self, c, station_id, offset, limit):
        if station_id is not None:
            self.station(station_id)
        data = rows(
            c,
            """SELECT * FROM stations WHERE (? IS NULL OR station_id=?)
                     ORDER BY station_id LIMIT ? OFFSET ?""",
            [station_id, station_id, limit, offset],
        )
        for s in data:
            s.pop("snapshot_utc")
            s.pop("od_label")
            s["candidate_ids"] = (s["candidate_ids"] or "").split("|") if s["candidate_ids"] else []
            coords = {k: s.pop(k) for k in ("stop_id", "latitude", "longitude", "route_ids")}
            s["snapshot_point"] = coords if s.pop("strict_match") else None
        return self.result(
            data,
            "OD station identifiers against the static feed",
            "station codes",
            (OD, G),
            offset=offset,
            limit=limit,
            total=1 if station_id else len(self.labels),
            strict_station_percent=percent(self.manifest["strict_ids"], len(self.labels)),
        )

    def matched(self, c, key, peer, start, end):
        """Only compare like units on identical dates. Never produce a combined value."""
        for name in (key, peer):
            self.service(name)
            if not name.startswith(("rail_lrt_", "rail_mrt_", "rail_monorail")):
                raise Blocked("Matched comparisons are limited to Rapid KL rail headline services.")
        if peer == key:
            raise Invalid("Select two different Rapid KL rail services.")
        windows = [self.window(c, s, start, end) for s in (key, peer)]
        result = []
        if any(not cov["reported_days"] for cov, _ in windows):
            status = "NO_DATA"
        elif any(
            cov["comparable_days"] != cov["calendar_days"] or len(info["regimes"]) != 1
            for cov, info in windows
        ):
            status = "INSUFFICIENT_COMPARABILITY"
        else:
            status = "READY"
            result = rows(
                c,
                """SELECT a.service_id, b.service_id AS peer,a.day,
                   a.trips AS service_trips,b.trips AS peer_trips
                   FROM headline a JOIN headline b ON a.day=b.day
                   WHERE a.service_id=? AND b.service_id=? AND a.day BETWEEN ? AND ?
                   AND a.comparable AND b.comparable ORDER BY a.day""",
                [key, peer, start, end],
            )
            check(len(result) == windows[0][0]["calendar_days"], "Unexpected matched period gap")
        return self.result(
            result,
            f"Identical dates for {key} and {peer}",
            "trips",
            (H,),
            status,
            [cov for cov, _ in windows],
            ["Coverage is in service then peer order. Require complete, stable windows for both."],
        )
