"""All identifiers are constants. Only pinned capture metadata is embedded into view DDL."""

import json

from .integrity import AUDIT, PACKAGE, RAW, check

HEAD = "ridership_headline.parquet"
OD = "ridership_od_rapidrail_daily"
A0 = "A0: All Stations"
KEYS = {
    "sources": "snapshot_id",
    "quality": "id",
    "stations": "station_id",
    "stage_headline": "date",
    "headline": "service_id day",
    "services": "service_id",
    "stage_od": "day origin_id destination_id",
    "od_ordinary": "day origin_id destination_id",
    "od_self": "day origin_id destination_id",
    "od_controls": "day origin_id destination_id",
    "pair_support": "edition origin_id destination_id",
    "od_editions": "edition",
    "metrics": "id",
    "service_months": "service_id month_start",
}


def literal(value):
    return "'" + str(value).replace("'", "''") + "'"


def dimensions(db):
    db.execute(
        """CREATE TABLE sources AS
        SELECT dataset,edition,source_owner,official_page,licence,licence_url,source_url,
               update_cadence,catalogue_as_of,catalogue_last_updated,publication_instant,
               download_utc::TIMESTAMPTZ AS downloaded_at,sha256 AS snapshot_id,
               observed_start::DATE AS first_day,observed_end::DATE AS last_day
        FROM read_csv(?,all_varchar=true) WHERE status='verified' ORDER BY dataset,edition""",
        [str(AUDIT / "source_registry.csv")],
    )
    db.execute(
        """CREATE TABLE quality AS SELECT id,severity,scope,quantity::BIGINT AS quantity,
               unit,evidence,status AS disposition FROM read_csv(?,all_varchar=true) ORDER BY id""",
        [str(AUDIT / "exceptions.csv")],
    )
    db.execute(
        """CREATE TABLE stations AS
        SELECT od_id AS station_id,od_name AS station_name,od_label,confidence,evidence,
        candidate_ids,origin_rows::BIGINT>0 AS as_origin,destination_rows::BIGINT>0 AS as_destination,
        snapshot_only_eligible::BOOLEAN AS strict_match, historical_eligible::BOOLEAN AS historical,
        CASE WHEN snapshot_only_eligible::BOOLEAN THEN proposed_stop_id END AS stop_id,
        CASE WHEN snapshot_only_eligible::BOOLEAN THEN lat::DOUBLE END AS latitude,
        CASE WHEN snapshot_only_eligible::BOOLEAN THEN lon::DOUBLE END AS longitude,
        CASE WHEN snapshot_only_eligible::BOOLEAN THEN route_ids END AS route_ids,
        snapshot_utc::TIMESTAMPTZ AS snapshot_utc
        FROM read_csv(?,all_varchar=true) ORDER BY station_id""",
        [str(AUDIT / "station_crosswalk.csv")],
    )
    db.execute(
        "CREATE TABLE metrics AS SELECT * FROM read_json_auto(?) ORDER BY id",
        [str(PACKAGE / "metrics.json")],
    )
    check(
        db.execute("select count(*) from metrics").fetchone()[0]
        == len(json.loads((PACKAGE / "metrics.json").read_text())),
        "Metric load",
    )


def headline(db, files):
    db.execute(f"""CREATE VIEW stage_headline AS SELECT *,{literal(files[HEAD]["sha256"])} AS snapshot_id
                  FROM read_parquet({literal(RAW / HEAD)})""")
    db.execute("""CREATE TABLE headline AS
        WITH cells AS (
            SELECT date AS day,service_id,trips,snapshot_id FROM stage_headline
            UNPIVOT INCLUDE NULLS (trips FOR service_id IN (COLUMNS(* EXCLUDE(date,snapshot_id))))
        ), regimes AS (
            SELECT *, CASE
            WHEN service_id='rail_lrt_shah_alam' AND day<'2026-06-29' THEN 'PRE_OPEN'
            WHEN service_id='bus_rkn' AND day>'2025-12-14' THEN 'OPERATOR_EXIT'
            WHEN service_id='rail_mrt_pjy' AND day<'2022-06-16' THEN 'PRE_OPEN'
            WHEN trips IS NULL THEN 'UNAVAILABLE'
            WHEN service_id='rail_mrt_pjy' AND day IN ('2022-06-16','2023-03-16')
              OR service_id='rail_lrt_shah_alam' AND day='2026-06-29' THEN 'OPENING_DAY'
            WHEN service_id='rail_mrt_pjy' AND day<'2023-03-16' THEN 'PHASE_ONE'
            WHEN service_id='rail_mrt_pjy' AND day<='2023-03-31'
              OR service_id='rail_lrt_shah_alam' AND day<='2026-07-31' THEN 'PROMOTION'
            WHEN service_id='rail_mrt_pjy' THEN 'FULL_LINE'
            ELSE 'REGULAR' END AS regime FROM cells
        )
        SELECT *,trips IS NOT NULL AND regime NOT IN ('PRE_OPEN','OPERATOR_EXIT') AS eligible,
        trips IS NOT NULL AND regime IN ('PHASE_ONE','FULL_LINE','REGULAR') AS comparable
        FROM regimes ORDER BY service_id,day""")
    db.execute("""CREATE TABLE services AS
        SELECT service_id,snapshot_id,min(day) FILTER(trips IS NOT NULL) AS first_reported,
        max(day) FILTER(trips IS NOT NULL) AS last_reported,min(day) FILTER(eligible) AS first_usable,
        max(day) FILTER(eligible) AS last_usable,count(*) AS calendar_days,count(trips) AS reported_days,
        count(*) FILTER(eligible) AS eligible_days,count(*) FILTER(comparable) AS comparable_days,
        count(*) FILTER(trips IS NULL) AS null_days,count(*) FILTER(trips=0) AS zero_days,
        'monthly audited' AS cadence,'latest_snapshot_only' AS vintage
        FROM headline GROUP BY service_id,snapshot_id ORDER BY service_id""")
    db.execute("""CREATE TABLE service_months AS SELECT service_id,date_trunc('month',day)::DATE AS month_start,
         count(*) AS calendar_days,count(trips) AS reported_days,count(*) FILTER(eligible) AS eligible_days,
         count(*) FILTER(comparable) AS comparable_days,count(*) FILTER(trips IS NULL) AS null_days,
         count(*) FILTER(trips=0) AS zero_days FROM headline GROUP BY ALL ORDER BY 1,2""")


def od_views(db, files):
    parts = []
    for name, info in sorted(files.items()):
        if not name.startswith("rapidrail_"):
            continue
        edition = int(name.split("_")[1])
        parts.append(f"""SELECT {edition} AS edition,{literal(info["sha256"])} AS snapshot_id,
          date AS source_time,date::DATE AS day,origin,destination,ridership AS trips,
          split_part(origin,':',1) AS origin_id,split_part(destination,':',1) AS destination_id,
          CASE WHEN origin='{A0}' OR destination='{A0}' THEN 'control'
               WHEN origin=destination THEN 'self' ELSE 'ordinary' END AS row_class
          FROM read_parquet({literal(RAW / name)})""")
    db.execute("CREATE VIEW stage_od AS " + " UNION ALL ".join(parts))
    db.execute("CREATE VIEW od_controls AS SELECT * FROM stage_od WHERE row_class='control'")
    db.execute("CREATE VIEW od_self AS SELECT * FROM stage_od WHERE row_class='self'")
    db.execute("""CREATE VIEW od_ordinary AS SELECT *,
      CASE WHEN starts_with(origin_id,'SA') OR starts_with(destination_id,'SA') THEN
           CASE WHEN day<'2026-06-29' THEN 'SA_PRE_OPEN'
                WHEN day<='2026-07-31' THEN 'SA_OPENING_HOLD' ELSE 'SA_SPARSE_HOLD' END
           WHEN starts_with(origin_id,'PYL') AND substr(origin_id,4)>='14' AND day<'2023-03-16'
                THEN 'PYL_PRE_FULL_LAUNCH'
           WHEN (starts_with(origin_id,'PYL') OR starts_with(destination_id,'PYL'))
                AND day BETWEEN '2023-03-16' AND '2023-03-31' THEN 'PYL_PROMOTION'
           ELSE 'PUBLISHED' END AS regime
      FROM stage_od WHERE row_class='ordinary'""")


def support(db):
    # The edition-year and midnight checks make the day-of-year bitset exact.
    db.execute("""CREATE TEMP TABLE checked_pairs AS
        SELECT edition,origin,destination,origin_id,destination_id,row_class,
        min(day) AS first_day,max(day) AS last_day,count(*) AS n,
        bit_count(bitstring_agg(dayofyear(day)::INTEGER,1,366)) AS observed,
        count(*) FILTER(trips=0) AS zeros,sum(trips)::BIGINT AS weight,
        count(*) FILTER(day IS NULL OR source_time<>day OR year(day)<>edition
            OR origin IS NULL OR destination IS NULL OR trips IS NULL OR trips<0) AS invalid
        FROM stage_od GROUP BY ALL""")
    db.execute("""CREATE TABLE pair_support AS
        SELECT edition,origin_id,destination_id,first_day,last_day,n AS days
        FROM checked_pairs WHERE row_class='ordinary' ORDER BY edition,origin_id,destination_id""")
    db.execute("""CREATE TABLE od_editions AS
       SELECT p.edition,min(first_day) AS first_day,max(last_day) AS last_day,
         sum(n)::BIGINT AS ordinary_rows,count(*) AS ordinary_pairs,
         count(distinct origin_id) AS origins,count(distinct destination_id) AS destinations,
         count(distinct origin_id) FILTER(starts_with(origin_id,'PYL')) AS pyl_origins,
         count(distinct destination_id) FILTER(starts_with(destination_id,'PYL')) AS pyl_destinations,
         count(*) FILTER(starts_with(origin_id,'SA') OR starts_with(destination_id,'SA')) AS sa_pairs,
         sum(weight) FILTER(a.strict_match AND b.strict_match)::BIGINT AS strict_weight,
         sum(weight)::BIGINT AS sample_weight,
         CASE WHEN sa_pairs=0 THEN 'ABSENT' WHEN max(last_day)<'2026-06-29'
              THEN 'PRE_OPEN' ELSE 'OPENING_AND_SPARSE_HOLD' END AS sa_regime,
         pyl_origins<>pyl_destinations AS pyl_asymmetric
       FROM checked_pairs p JOIN stations a ON p.origin_id=a.station_id
       JOIN stations b ON p.destination_id=b.station_id
       WHERE row_class='ordinary' GROUP BY p.edition ORDER BY p.edition""")


def transform(db, files):
    db.execute("SET timezone='UTC'")
    dimensions(db)
    headline(db, files)
    od_views(db, files)
    support(db)
