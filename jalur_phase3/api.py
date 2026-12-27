"""Add-only analytics layer. Phase 2 code and frozen gate artifacts never change."""
from contextlib import asynccontextmanager
from datetime import date,timedelta
from pathlib import Path
import hashlib,json
from typing import Literal,Annotated
from fastapi import Query
from jalur.api import create_app,Civil,ServiceID,StationID,Limit,Offset
from jalur.integrity import ROOT,OUT,stamp,sha,check,IntegrityError
from jalur.models import Change,Matched,Pair
from jalur.repository import Invalid,Blocked,span,coverage
from jalur_phase3 import engine as e
from jalur_phase3.models import *
PACKAGE=Path(__file__).resolve().parent
PREFIX="/api/v1/analytics"
FILES=("__init__.py","api.py","engine.py","models.py","serve.py")
Granularity=Literal["day","week","month"]

def verify_gates():
    from jalur.integrity import verify_release as verify_public
    return verify_public()

def analytics_version(data_version):
    identity={"data_version":data_version,"source":{name:sha(PACKAGE/name) for name in FILES},
              "phase2_api":{name:sha(ROOT/"jalur"/name) for name in ("api.py","repository.py","models.py")},
              "methods":e.METHODS}
    digest=hashlib.sha256(json.dumps(identity,sort_keys=True,separators=(",",":")).encode()).hexdigest()
    return "analytics-3.0.0-"+digest[:16]

def create_phase3_app(out=OUT):
    app=create_app(out)
    original=app.router.lifespan_context
    @asynccontextmanager
    async def lifespan(instance):
        verify_gates()
        async with original(instance):
            instance.state.analytics_version=analytics_version(instance.state.repo.version)
            tracked=[PACKAGE/n for n in FILES]+[ROOT/"PUBLIC_RELEASE_MANIFEST.json"]+[ROOT/"jalur"/n for n in ("api.py","repository.py","models.py")]
            instance.state.analytics_stamps={p:stamp(p) for p in tracked}
            yield
    app.router.lifespan_context=lifespan
    app.title="JALUR · local evidence analytics Phase 3"
    app.version="3.0.0"
    app.description+=" Phase 3 methods use coverage-aware descriptive calculations only. No forecasting, network aggregation, route inference, UI or external services."
    def repo():
        try:check(all(stamp(p)==sig for p,sig in app.state.analytics_stamps.items()),"Analytics code changed")
        except OSError as ex:raise IntegrityError("Analytics evidence unavailable") from ex
        r=app.state.repo;r.verify();return r
    def add(payload,method):
        payload["meta"].update(analytics_version=app.state.analytics_version,method_id=method,method_version=e.METHODS[method]["version"],method_policy=e.METHODS[method]["policy"])
        repo()
        return payload
    def report(r,method,data,scope,unit,families,status,windows,warnings=()):
        return add(r.result(data,scope,unit,families,status,windows,warnings),method)
    def svc_status(rows,n):
        return "NO_DATA" if not any(x["trips"] is not None for x in rows) else ("READY" if len(rows)==n and all(x["comparable"] for x in rows) and len({x["regime"] for x in rows})==1 else "RESTRICTED")
    @app.get(PREFIX+"/methodology")
    @app.get(PREFIX+"/methods",include_in_schema=False)
    def methods()->Methods:
        r=repo()
        return dict(analytics_version=app.state.analytics_version,data_version=r.version,methods=[dict(id=k,**v) for k,v in e.METHODS.items()])
    @app.get(PREFIX+"/services/{service_id}/trend")
    def service_trend(service_id:ServiceID,start:Civil,end:Civil,granularity:Granularity="month")->AnalyticsResponse[ServiceBucket]:
        r=repo();n=span(start,end,3660)
        before=start-timedelta(days=min(27,(start-date.min).days))
        with r.cursor() as c:
            r.service(service_id)
            from jalur.validation import rows as fetch
            rows=fetch(c,"SELECT day,trips,eligible,comparable,regime FROM headline WHERE service_id=? AND day BETWEEN ? AND ? ORDER BY day",[service_id,before,end])
            cov,_=r.window(c,service_id,start,end)
        requested=[x for x in rows if start<=x["day"]<=end]
        return report(r,"service_trend",e.bucket_service(rows,start,end,granularity),f"{service_id} · {granularity} buckets","trips and coverage",("ridership_headline",),svc_status(requested,n),[cov],["Partial calendar buckets are marked; totals require complete comparable dates within each bucket. Trailing means need 7/28 complete comparable days in a single regime."])
    @app.get(PREFIX+"/services/{service_id}/compare")
    def compare(service_id:ServiceID,period_a_start:Civil,period_a_end:Civil,period_b_start:Civil,period_b_end:Civil)->AnalyticsResponse[Change]:
        r=repo()
        with r.cursor() as c:return add(r.compare(c,service_id,period_a_start,period_a_end,period_b_start,period_b_end),"service_compare")
    @app.get(PREFIX+"/services/{service_id}/yoy")
    def yoy(service_id:ServiceID,start:Civil,end:Civil)->AnalyticsResponse[Change]:
        r=repo();span(start,end,3660)
        try:a=start.replace(year=start.year-1);b=end.replace(year=end.year-1)
        except ValueError:raise Invalid("No exact previous-year civil date (leap day or minimum year).")
        with r.cursor() as c:
            return add(r.compare(c,service_id,a,b,start,end),"service_yoy")
    @app.get(PREFIX+"/services/{service_id}/matched")
    def matched(service_id:ServiceID,peer:Annotated[str,Query(pattern=r"^[a-z][a-z0-9_]{0,47}$")],start:Civil,end:Civil)->AnalyticsResponse[Matched]:
        r=repo()
        with r.cursor() as c:return add(r.matched(c,service_id,peer,start,end),"service_matched")
    @app.get(PREFIX+"/services/{service_id}/calendar")
    def calendar_profile(service_id:ServiceID,start:Civil,end:Civil,kind:Literal["weekday","month","weekday_weekend","weekday_month","holiday"]="weekday")->AnalyticsResponse[CalendarBin]:
        r=repo();n=span(start,end,3660)
        if kind=="holiday":raise Blocked("Holiday profile unavailable: no complete verified state/federal holiday and substitution calendar in the frozen snapshot.")
        with r.cursor() as c:
            rows=e.service_rows(r,c,service_id,start,end);cov,_=r.window(c,service_id,start,end)
        status=svc_status(rows,n)
        return report(r,"calendar_profile",e.calendar_profile(rows,start,end,kind),f"{service_id} · {kind} profile","trips and coverage",("ridership_headline",),"INSUFFICIENT_COMPARABILITY" if status=="RESTRICTED" else status,[cov],["ISO weekday 1=Monday…7=Sunday; month 1–12; weekday_weekend 1=weekday,2=weekend; heatmap includes explicit month and weekday. No comprehensive holiday calendar or hourly rush-hour inference."])
    @app.get(PREFIX+"/services/{service_id}/anomalies")
    def anomaly(service_id:ServiceID,start:Civil,end:Civil)->AnalyticsResponse[Anomaly]:
        r=repo();n=span(start,end,3660);before=start-timedelta(days=min(56,(start-date.min).days))
        with r.cursor() as c:
            r.service(service_id)
            # Raw immutable table; requested rows plus bounded prior baseline only.
            from jalur.validation import rows as fetch
            rows=fetch(c,"SELECT day,trips,comparable,regime FROM headline WHERE service_id=? AND day BETWEEN ? AND ? ORDER BY day",[service_id,before,end])
            cov,_=r.window(c,service_id,start,end)
        return report(r,"same_weekday_anomaly",e.anomalies(rows,start,end),f"{service_id} · trailing same-weekday review","trips and robust score",("ridership_headline",),"RESTRICTED" if cov["reported_days"] else "NO_DATA",[cov],["Flag means unusual versus the preceding same-weekday baseline, not a cause or forecast."])
    @app.get(PREFIX+"/od/pair-trend")
    @app.get(PREFIX+"/od/trend",include_in_schema=False)
    def od_trend(origin:StationID,destination:StationID,start:Civil,end:Civil,granularity:Granularity="month")->AnalyticsResponse[ODBucket]:
        r=repo();span(start,end,1461)
        rows=[]
        with r.cursor() as c:
            a=start
            while a<=end:
                b=a+timedelta(days=min(365,(end-a).days))
                rows.extend(e.od_rows(r,c,origin,destination,a,b))
                if b==end:break
                a=b+timedelta(days=1)
        return report(r,"od_trend",e.bucket_od(rows,start,end,granularity) if rows else [],f"{origin} → {destination} published sample","published trips and coverage",("ridership_od_rapidrail_daily",),"RESTRICTED" if rows else "NO_DATA",[coverage(start,end,len(rows),None,sum(not x["review_hold"] for x in rows))],["Absent orientations never become zero; thresholds withhold held/incomplete subtotal."])
    @app.get(PREFIX+"/od/pair-compare")
    @app.get(PREFIX+"/od/compare",include_in_schema=False)
    def od_pair_compare(origin:StationID,destination:StationID,period_a_start:Civil,period_a_end:Civil,period_b_start:Civil,period_b_end:Civil)->AnalyticsResponse[ODChange]:
        r=repo();span(period_a_start,period_a_end,366);span(period_b_start,period_b_end,366)
        with r.cursor() as c:
            a=e.od_rows(r,c,origin,destination,period_a_start,period_a_end);b=e.od_rows(r,c,origin,destination,period_b_start,period_b_end)
        status,data,cov,reason=e.od_compare(a,b,period_a_start,period_a_end,period_b_start,period_b_end)
        for row in data:row.update(origin=origin,destination=destination)
        return report(r,"od_compare",data,f"{origin} → {destination}; one pair, two windows","published trips and percent",("ridership_od_rapidrail_daily",),status,cov,[reason])
    @app.get(PREFIX+"/od/support")
    def od_support(side:Literal["origin","destination"],station_id:StationID,start:Civil,end:Civil,limit:Limit=25,offset:Offset=0)->AnalyticsResponse[Pair]:
        r=repo()
        with r.cursor() as c:return add(r.explore(c,side,station_id,start,end,offset,limit),"od_support")
    @app.get(PREFIX+"/services/{service_id}/findings")
    def service_findings(service_id:ServiceID,start:Civil,end:Civil)->AnalyticsResponse[Finding]:
        r=repo();n=span(start,end,3660)
        before=start-timedelta(days=min(56,(start-date.min).days))
        with r.cursor() as c:
            rows=e.service_rows(r,c,service_id,start,end);cov,_=r.window(c,service_id,start,end)
            from jalur.validation import rows as fetch
            history=fetch(c,"SELECT day,trips,comparable,regime FROM headline WHERE service_id=? AND day BETWEEN ? AND ? ORDER BY day",[service_id,before,end])
        endpoint=PREFIX+f"/services/{service_id}/trend?start={start}&end={end}&granularity=day"
        data=[dict(id="coverage",text=f"{cov['reported_days']} of {n} calendar days have a numeric source report.",evidence_endpoint=endpoint,values={"reported_days":cov["reported_days"],"calendar_days":n}),
              dict(id="comparable_coverage",text=f"{cov['comparable_days']} of {n} days qualify for comparison.",evidence_endpoint=endpoint,values={"comparable_days":cov["comparable_days"],"calendar_days":n})]
        status=svc_status(rows,n)
        if status=="READY":
            total=sum(x["trips"] for x in rows);data.append(dict(id="comparable_total",text=f"The complete stable service window records {total:,} trips.",evidence_endpoint=endpoint,values={"trips":total}))
        anomaly_rows=e.anomalies(history,start,end)
        flags=sum(x["flagged"] for x in anomaly_rows);zero_mad=sum(x["status"]=="ZERO_MAD_CHANGE" for x in anomaly_rows)
        scored=sum(x["score"] is not None for x in anomaly_rows)
        data.append(dict(id="trailing_review",text=f"{flags} of {scored} scored dates crossed the trailing robust threshold; {zero_mad} zero-MAD changes remain separate review records, not statistical flags.",evidence_endpoint=PREFIX+f"/services/{service_id}/anomalies?start={start}&end={end}",values={"flagged_dates":flags,"scored_dates":scored,"zero_mad_changes":zero_mad}))
        return report(r,"service_findings",data,f"{service_id} observed evidence","days and trips",("ridership_headline",),status,[cov])
    @app.get(PREFIX+"/od/findings")
    def od_findings(origin:StationID,destination:StationID,start:Civil,end:Civil)->AnalyticsResponse[Finding]:
        r=repo();n=span(start,end,366)
        with r.cursor() as c:rows=e.od_rows(r,c,origin,destination,start,end)
        held=sum(x["review_hold"] for x in rows);endpoint=PREFIX+f"/od/trend?origin={origin}&destination={destination}&start={start}&end={end}&granularity=day"
        data=[dict(id="pair_presence",text=f"{len(rows)} of {n} requested dates contain a published ordinary pair record.",evidence_endpoint=endpoint,values={"published_days":len(rows),"calendar_days":n}),
              dict(id="review_holds",text=f"{held} published rows are marked review-only. Absent dates remain unknown.",evidence_endpoint=endpoint,values={"review_hold_rows":held,"absent_dates":n-len(rows)})]
        if len(rows)==n and not held:
            total=sum(x["published_trips"] for x in rows)
            data.append(dict(id="published_subtotal",text=f"The selected directed cells record {total:,} trips across all {n} requested dates. This is a published sample subtotal, not complete demand.",evidence_endpoint=endpoint,values={"published_trips":total,"published_days":n}))
        return report(r,"od_findings",data,f"{origin} → {destination} published support evidence","days",("ridership_od_rapidrail_daily",),"RESTRICTED" if rows else "NO_DATA",[coverage(start,end,len(rows),None,len(rows)-held)])
    return app
app=create_phase3_app()
