"""Validate the entire build before any version is selected."""

import csv
import io
import json
import re
from collections import defaultdict
from zipfile import ZipFile

from .integrity import AUDIT, PACKAGE, RAW, check
from .transform import A0, HEAD, KEYS


def rows(db, sql, args=()):
    result = db.execute(sql, args)
    keys = [f[0] for f in result.description]
    return [dict(zip(keys, r)) for r in result.fetchall()]


def reference(file):
    with (AUDIT / file).open() as f:
        return list(csv.DictReader(f))


def station_checks(db):
    # Do not accept a confidence string as proof. Rejoin the captured GTFS identifiers.
    with ZipFile(RAW / "rapid-rail-kl.zip") as archive:

        def read(name):
            return csv.DictReader(io.StringIO(archive.read(name + ".txt").decode("utf-8-sig")))

        stops = {s["stop_id"]: s for s in read("stops")}
        trips = {t["trip_id"]: t["route_id"] for t in read("trips")}
        routes = defaultdict(set)
        for item in read("stop_times"):
            routes[item["stop_id"]].add(trips[item["trip_id"]])
    prefixes = {
        "AG": "AG",
        "KG": "KGL",
        "KJ": "KJ",
        "MR": "MR",
        "PYL": "PYL",
        "SA": "SA",
        "SP": "PH",
    }

    def norm(name):
        return re.sub("[^a-z0-9]", "", name.lower())

    for r in rows(db, "FROM stations"):
        code = r["station_id"]
        s = stops.get(code)
        eligible = False
        if s:
            lat, lon = float(s["stop_lat"]), float(s["stop_lon"])
            eligible = (
                norm(r["station_name"]) == norm(s["stop_name"])
                and prefixes[code[:-2]] in routes[code]
                and -90 <= lat <= 90
                and -180 <= lon <= 180
                and (lat, lon) != (0, 0)
            )
        check(
            eligible == r["strict_match"] == (r["confidence"] == "strict") and not r["historical"],
            "Unverified stop",
        )
        if eligible:
            check(
                (code, lat, lon) == (r["stop_id"], r["latitude"], r["longitude"])
                and set(r["route_ids"].split("|")) == routes[code],
                "GTFS mismatch",
            )
        else:
            check(
                all(r[k] is None for k in ["stop_id", "latitude", "longitude", "route_ids"]),
                "Geography leaked",
            )
    check(
        db.execute("""WITH labels AS (
        SELECT origin_id AS id,origin AS label FROM checked_pairs WHERE origin_id<>'A0'
        UNION SELECT destination_id,destination FROM checked_pairs WHERE destination_id<>'A0')
        SELECT count(*) FROM labels FULL JOIN stations ON id=station_id
        WHERE label IS DISTINCT FROM od_label""").fetchone()[0]
        == 0,
        "Station labels disagree",
    )


def reconcile(db, side, other):
    # Query original labels directly and include self in the control.
    results = rows(
        db,
        f"""WITH daily AS (
       SELECT day,{side}, count(*) FILTER({other}=?) AS n,
       sum(trips) FILTER({other}=?) AS margin, sum(trips) FILTER({other}<>?) AS detail,
       coalesce(sum(trips) FILTER({other}<>? AND origin<>destination),0) AS ordinary
       FROM stage_od WHERE {side}<>? GROUP BY 1,2)
       SELECT count(*) AS tested, count(*) FILTER(n<>1 OR margin IS DISTINCT FROM detail) AS failed,
       count(*) FILTER(margin IS DISTINCT FROM ordinary) AS excluding_self_failed FROM daily""",
        [A0] * 5,
    )[0]
    check(
        results["failed"] == 0 and results["excluding_self_failed"] > 0,
        "Margin reconciliation failed",
    )
    return results


def validate(db, files):
    counts = {}
    contracts = {}
    for table, key in KEYS.items():
        contracts[table] = {
            "key": key.split(),
            "fields": {r[0]: r[1] for r in db.execute("DESCRIBE " + table).fetchall()},
        }
        if table.startswith("stage_od") or table in ("od_self", "od_ordinary", "od_controls"):
            continue
        fields = ",".join(key.split())
        n, unique = db.execute(
            f"SELECT count(*),count(DISTINCT ({fields})) FROM {table}"
        ).fetchone()
        check(n > 0 and n == unique, f"Key error {table}")
        counts[table] = n
    check(
        counts["stage_headline"] == files[HEAD]["coverage"]["rows"]
        and counts["headline"] == counts["services"] * counts["stage_headline"],
        "Lost service cells",
    )
    services = rows(db, "FROM services ORDER BY service_id")
    expected = reference("headline_summary.csv")
    for actual, ref in zip(services, expected, strict=True):
        for field, old in [
            ("service_id", "service"),
            ("null_days", "nulls"),
            ("zero_days", "zeros"),
        ] + [
            (k, k)
            for k in (
                "first_reported",
                "last_reported",
                "first_usable",
                "last_usable",
                "reported_days",
                "eligible_days",
            )
        ]:
            check(str(actual[field]) == ref[old], f"Headline disagreement {field}")
    matches = rows(
        db,
        """SELECT service_id, count(*) FILTER(eligible AND day BETWEEN '2023-04-01' AND '2026-11-30')
                   = datediff('day',date '2023-04-01',date '2026-11-30')+1 AS complete
                   FROM headline GROUP BY 1 ORDER BY 1""",
    )
    complete = [r["service_id"] for r in matches if r["complete"]]
    check(
        complete
        == sorted(
            r["service"]
            for r in reference("forecast_samples.csv")
            if r["sample_complete"] == "True"
        ),
        "Retrospective window disagreement",
    )
    check(
        db.execute("""SELECT count(*) FROM checked_pairs WHERE n<>observed OR invalid<>0
           OR origin_id='A0' AND destination_id='A0'""").fetchone()[0]
        == 0,
        "OD duplicate, invalid or grand total",
    )
    station_checks(db)
    editions = rows(db, "FROM od_editions ORDER BY edition")
    for r, ref in zip(editions, reference("od_quality_by_year.csv"), strict=True):
        edition = r["edition"]
        info = files[f"rapidrail_{edition}_daily.parquet"]["coverage"]
        check(
            str(edition) == ref["year"]
            and r["first_day"].isoformat() == info["min_date"]
            and r["last_day"].isoformat() == info["max_date"],
            "Edition boundary",
        )
        days = (r["last_day"] - r["first_day"]).days + 1
        n, lo, hi = db.execute(
            "SELECT sum(n),min(observed),max(observed) FROM checked_pairs WHERE edition=?",
            [edition],
        ).fetchone()
        check(
            n == info["rows"] and lo == hi == days == info["calendar_days"],
            "Incomplete published keys",
        )
        for k in [
            "ordinary_rows",
            "ordinary_pairs",
            "origins",
            "destinations",
            "pyl_origins",
            "pyl_destinations",
        ]:
            check(r[k] == int(ref[k]), f"Edition disagreement {k}")
        check(r["sample_weight"] == int(ref["ordinary_trips"]), "Ordinary trips mismatch")
    check(
        all((b["first_day"] - a["last_day"]).days == 1 for a, b in zip(editions, editions[1:])),
        "Gap or overlap",
    )
    for view, kind, key in [
        ("od_ordinary", "ordinary", "ordinary_rows"),
        ("od_self", "self", "self_rows"),
        ("od_controls", "control", "aggregate_rows"),
    ]:
        n = db.execute(f"SELECT count(*) FROM {view}").fetchone()[0]
        check(
            n == sum(int(x[key]) for x in reference("od_quality_by_year.csv")),
            f"Wrong {kind} count",
        )
        counts[view] = n
    counts["stage_od"] = sum(counts[x] for x in ("od_ordinary", "od_self", "od_controls"))
    check(
        counts["stage_od"]
        == sum(f["coverage"]["rows"] for n, f in files.items() if n.startswith("rapidrail_")),
        "Partition",
    )
    margins = {
        "origin": reconcile(db, "origin", "destination"),
        "destination": reconcile(db, "destination", "origin"),
    }
    check(sum(m["tested"] for m in margins.values()) == counts["od_controls"], "Missing controls")
    check(
        rows(db, "FROM metrics ORDER BY id")
        == sorted(json.loads((PACKAGE / "metrics.json").read_text()), key=lambda x: x["id"]),
        "Metric registry disagreement",
    )
    return dict(
        contracts=contracts,
        counts=counts,
        margins=margins,
        editions=editions,
        strict_ids=db.execute("SELECT count(*) FROM stations WHERE strict_match").fetchone()[0],
        sample_complete_services=complete,
        headline_eligible=sum(s["eligible_days"] for s in services),
        headline_comparable=sum(s["comparable_days"] for s in services),
    )
