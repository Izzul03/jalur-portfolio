"""Coverage-aware deterministic analytics over the frozen Phase 2 repository."""
from collections import defaultdict
from datetime import date, timedelta
from statistics import median
import calendar
from jalur.repository import Invalid, Blocked, coverage, percent, span

DAY=timedelta(days=1)
METHODS={
 "service_trend":{"version":"1.0","grain":"one service x clipped civil bucket","policy":"A total is returned only for complete comparable, single-regime dates. Daily source values remain visible, including held values. 7/28-day trailing mean uses only full comparable same-regime history ending at the bucket end."},
 "service_yoy":{"version":"1.0","grain":"one service × same calendar date window in adjacent years","policy":"Shift the requested dates one year backward exactly, then enforce Phase 2 weekday, stable regime and coverage checks. Leap-day without a corresponding prior date is not comparable."},
 "service_compare":{"version":"1.0","grain":"one service x two disjoint windows","policy":"Equal day counts and weekday mix, one stable identical regime, complete comparable coverage, positive baseline."},
 "service_matched":{"version":"1.0","grain":"two Rapid KL services x identical date","policy":"Separate original values only; both entire windows must be complete and stable."},
 "calendar_profile":{"version":"1.0","grain":"one service x weekday/weekend, weekday, month-of-year or weekday-by-month","policy":"Mean, median and linear 25th/75th percentile over one complete comparable, stable requested window; counts and coverage disclosed. No seasonality or causal claim."},
 "same_weekday_anomaly":{"version":"1.0","grain":"one service x civil date","policy":"Up to eight preceding calendar weeks, same weekday and same comparable regime; minimum four comparable observations. Median/MAD, robust score 0.67448975*(x-median)/MAD, abs(score)>=3.5. Zero MAD has separate equal/change labels, null score and no statistical flag. No future data."},
 "od_trend":{"version":"1.0","grain":"one published directed ordinary pair x clipped civil bucket","policy":"No A0 or self; absent pair not zero; day source values retained. Bucket totals withheld for missing or review-held dates. Published sample only."},
 "od_compare":{"version":"1.0","grain":"one directed ordinary pair x disjoint windows","policy":"Equal calendar lengths and weekday mix, complete pair-day coverage and no held rows; positive baseline. Published pair subtotal only."},
 "od_support":{"version":"1.0","grain":"one endpoint x counterpart support","policy":"Use Phase 2 lexical pages and pair-day presence; no trip counts or ranking."},
 "service_findings":{"version":"1.0","grain":"one service x requested civil window","policy":"Deterministic explicitly sourced numerical observations; no causal claims or unchecked future observations."},
 "od_findings":{"version":"1.0","grain":"one directed ordinary pair x requested civil window","policy":"Deterministic support/hold findings only; no complete demand, direction reconstruction or network inference."}
}

def eachday(start,end):
    return (start+timedelta(days=i) for i in range((end-start).days+1))

def bucket_key(d,g):
    if g=="day":return d
    if g=="week":return max(date.min,d-timedelta(days=min(d.weekday(),(d-date.min).days)))
    return d.replace(day=1)

def bucket_end(k,g):
    if g=="day":return k
    if g=="week":return k+timedelta(days=min(6,(date.max-k).days))
    return k.replace(day=calendar.monthrange(k.year,k.month)[1])

def groups(start,end,g):
    result={}
    for d in eachday(start,end):
        key=bucket_key(d,g)
        if key not in result:result[key]=[d,d,1]
        else:result[key][1]=d;result[key][2]+=1
    return result

def service_rows(repo,c,key,start,end):
    repo.service(key)
    return repo.history(c,key,start,end)["data"]

def od_rows(repo,c,origin,destination,start,end):
    return repo.journeys(c,origin,destination,start,end)["data"]

def bucket_service(rows,start,end,granularity):
    by=defaultdict(list)
    for r in rows:
        if start<=r["day"]<=end:by[bucket_key(r["day"],granularity)].append(r)
    lookup={r["day"]:r for r in rows}
    out=[]
    for key,(a,b,n) in groups(start,end,granularity).items():
        selected=by[key]; reported=sum(x["trips"] is not None for x in selected)
        eligible=sum(x["eligible"] for x in selected); comparable=sum(x["comparable"] for x in selected)
        regimes=sorted({x["regime"] for x in selected})
        ready=comparable==n and len(regimes)==1
        rolling={}
        for length in (7,28):
            hist=[lookup.get(b-timedelta(days=i)) for i in range(length) if (b-date.min).days>=i]
            valid=[r for r in hist if r and r["comparable"]]
            complete=len(valid)==length and len({r["regime"] for r in valid})==1
            rolling[f"rolling_{length}_comparable_days"]=len(valid)
            rolling[f"rolling_{length}_mean_trips"]=round(sum(r["trips"] for r in valid)/length,6) if complete else None
        out.append(dict(start=a,end=b,calendar_days=n,full_bucket=(a==key and b==bucket_end(key,granularity)),
            reported_days=reported,reported_percent=percent(reported,n),eligible_days=eligible,comparable_days=comparable,
            missing_days=n-reported,held_days=reported-comparable,regimes=regimes,
            published_value=(selected[0]["trips"] if granularity=="day" and selected else None),
            comparable_trips=sum(x["trips"] for x in selected) if ready else None,
            status="READY" if ready else ("NO_DATA" if not reported else "RESTRICTED"),**rolling))
    return out

def bucket_od(rows,start,end,granularity):
    by=defaultdict(list)
    for r in rows:by[bucket_key(r["day"],granularity)].append(r)
    out=[]
    for key,(a,b,n) in groups(start,end,granularity).items():
        selected=by[key];reported=len(selected);eligible=sum(not x["review_hold"] for x in selected)
        out.append(dict(start=a,end=b,calendar_days=n,full_bucket=(a==key and b==bucket_end(key,granularity)),
             reported_days=reported,reported_percent=percent(reported,n),held_days=reported-eligible,
             comparable_days=eligible,missing_days=n-reported,regimes=sorted({x["regime"] for x in selected}),
             published_value=(selected[0]["published_trips"] if granularity=="day" and selected else None),
             published_subtotal=sum(x["published_trips"] for x in selected) if eligible==n else None,
             status="NO_DATA" if not reported else "RESTRICTED"))
    return out

def quartile(values,q):
    a=sorted(values);p=(len(a)-1)*q;lo=int(p);hi=min(lo+1,len(a)-1)
    return round(a[lo]+(a[hi]-a[lo])*(p-lo),6)

def calendar_profile(rows,start,end,kind):
    n=(end-start).days+1
    ready=len(rows)==n and all(x["comparable"] for x in rows) and len({x["regime"] for x in rows})==1
    lookup={x["day"]:x for x in rows}
    getkey={"weekday":lambda d:(d.weekday()+1,None,None),"month":lambda d:(d.month,None,None),"weekday_weekend":lambda d:(1 if d.weekday()<5 else 2,None,None),"weekday_month":lambda d:((d.month-1)*7+d.weekday()+1,d.month,d.weekday()+1)}[kind]
    buckets=defaultdict(list)
    for d in eachday(start,end):buckets[getkey(d)].append(lookup.get(d))
    out=[]
    for (key,month,weekday),rs in sorted(buckets.items()):
        values=[r["trips"] for r in rs if r and r["comparable"]]
        out.append(dict(category=key,month=month,weekday=weekday,calendar_days=len(rs),reported_days=sum(r is not None and r["trips"] is not None for r in rs),
            comparable_days=len(values),q25_trips=quartile(values,.25) if ready and values else None,q75_trips=quartile(values,.75) if ready and values else None,mean_trips=round(sum(values)/len(values),6) if ready and values else None,
            median_trips=float(median(values)) if ready and values else None,
            status="READY" if ready else "INSUFFICIENT_COMPARABILITY"))
    return out

def anomaly_point(point,history):
    d=point["day"]; observed=point["trips"]
    base=[r for r in history if date.min<=r["day"]<d and 0<(d-r["day"]).days<=56 and r["day"].weekday()==d.weekday()
          and r["comparable"] and r["regime"]==point["regime"] and r["trips"] is not None]
    base=sorted(base,key=lambda r:r["day"])[-8:]
    result=dict(day=d,published_trips=observed,regime=point["regime"],baseline_count=len(base),
        baseline_dates=[r["day"] for r in base],baseline_median=None,mad=None,score=None,flagged=False,status="INSUFFICIENT_BASELINE")
    if observed is None:result["status"]="NO_DATA";return result
    if not point["comparable"]:result["status"]="HELD";return result
    if len(base)<4:return result
    vals=[r["trips"] for r in base];mid=float(median(vals));mad=float(median(abs(x-mid) for x in vals))
    result.update(baseline_median=mid,mad=mad)
    if mad==0:
        result["status"]="ZERO_MAD_EQUAL" if observed==mid else "ZERO_MAD_CHANGE"
        return result
    score=0.67448975*(observed-mid)/mad
    result.update(score=round(score,6),flagged=abs(score)>=3.5,status=("FLAGGED" if abs(score)>=3.5 else "WITHIN_THRESHOLD"))
    return result

def anomalies(rows,start,end):
    lookup={r["day"]:r for r in rows};out=[]
    for d in eachday(start,end):
        current=lookup.get(d) or dict(day=d,trips=None,comparable=False,regime="UNAVAILABLE")
        # Pass only up to eight actual preceding calendar dates, never current or future.
        prev=[lookup[d-timedelta(days=7*i)] for i in range(1,9)
              if (d-date.min).days>=7*i and d-timedelta(days=7*i) in lookup]
        out.append(anomaly_point(current,prev))
    return out

def od_compare(a,b,a_start,a_end,b_start,b_end):
    n=(a_end-a_start).days+1;m=(b_end-b_start).days+1
    ca=coverage(a_start,a_end,len(a),None,sum(not r["review_hold"] for r in a))
    cb=coverage(b_start,b_end,len(b),None,sum(not r["review_hold"] for r in b))
    if not a or not b:return "NO_DATA",[],[ca,cb],"One period has no published records."
    if a_end>=b_start or n!=m or (n%7 and a_start.weekday()!=b_start.weekday()):
        return "INSUFFICIENT_COMPARABILITY",[],[ca,cb],"A must precede B, have equal day counts and weekday mix."
    if len(a)!=n or len(b)!=m or any(r["review_hold"] for r in a+b):
        return "INSUFFICIENT_COMPARABILITY",[],[ca,cb],"Missing or review-held pair days."
    av=sum(r["published_trips"] for r in a);bv=sum(r["published_trips"] for r in b)
    if av<=0:return "INSUFFICIENT_COMPARABILITY",[],[ca,cb],"Published baseline is zero."
    return "RESTRICTED",[dict(a_published_trips=av,b_published_trips=bv,difference_trips=bv-av,change_percent=percent(bv-av,av))],[ca,cb],"Comparable published pair-day subtotal; not full demand and no causal attribution."
