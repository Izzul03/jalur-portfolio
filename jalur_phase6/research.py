"""Immutable phase5 artefact reader. No training, extrapolation or live data."""
import csv, hashlib, io, json
from collections import defaultdict
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from jalur.integrity import ROOT, sha
from jalur.repository import Blocked, Invalid
from pydantic import BaseModel

P=ROOT/'audit/phase5'
LABEL="RETROSPECTIVE LATEST REVISED"
PRIOR_MANIFESTS=("audit/checksums.sha256","audit/phase2/checksums.sha256","audit/phase3/checksums.sha256","audit/phase4/checksums.sha256","audit/phase5/checksums.sha256")
def verify_prior():
    from jalur.integrity import verify_release as verify_public
    return verify_public()

class ReplayDay(BaseModel):
    target_date: date
    issue_date: date
    information_cutoff: date
    horizon_day: int
    information_gap_days: int
    actual: int
    baseline: float
    prediction: float
    absolute_error: float
    baseline_absolute_error: float
    basis_dates: list[date]
    model_sha256: str|None
    feature_sha256: str|None

class ReplayMetric(BaseModel):
    scored_targets:int
    calendar_targets:int
    coverage_percent:float
    mae:float|None
    wape:float|None

class ReplayReport(BaseModel):
    label:str
    service:str
    split:str
    delay_months:int
    method:str
    nomination:str
    selected_month:str
    from_date:date
    to_date:date
    data:list[ReplayDay]
    score:ReplayMetric
    baseline_score:ReplayMetric
    model_decision:dict
    sensitivity:dict|None
    provenance:dict

def metric(rows,field):
    n=len(rows); total=sum(x.actual for x in rows)
    err=sum(getattr(x,field) for x in rows)
    return ReplayMetric(scored_targets=n,calendar_targets=n,coverage_percent=100.0 if n else 0,mae=err/n if n else None,wape=100*err/total if total else None)
def csv_rows(name):
    with (P/name).open(newline="",encoding="utf8") as f: return list(csv.DictReader(f))

class Evidence:
    def __init__(self):
        self.count=verify_prior()
        self.protocol=json.loads((ROOT/'jalur_phase5/protocol.json').read_text())
        self.gate=json.loads((P/'gate5.json').read_text())
        if self.gate['result']!='PASS' or self.gate['operational_forecast_validity']!='NONE': raise RuntimeError("Unexpected Gate 5")
        self.services={r['service']:r for r in csv_rows('target_screen.csv')}
        self.decisions={r['service']:r for r in csv_rows('model_decisions.csv')}
        self.sensitivity={(r['service'],int(r['delay_months']),r['method']):r for r in csv_rows('monthly_block_sensitivity.csv')}
        self.rows=defaultdict(dict)
        self.provenance={"label":LABEL,"data_version":json.loads((ROOT/'data/derived/current.json').read_text())['version'],"snapshot_date":"2026-12-26","protocol_sha256":sha(ROOT/'jalur_phase5/protocol.json'),"selection_sha256":self.gate['selection_sha256'],"source_sha256":self.gate['source_sha256'],"gate5_sha256":sha(P/'gate5.json'),"historical_publication_times":"UNKNOWN","operational_validity":"NONE","expiry":self.gate['expiry']}
        self.prediction_hashes={split:sha(P/(split+"_predictions.csv")) for split in ("validation","holdout")}
        count=0
        for split in ('validation','holdout'):
            for r in csv_rows(split+'_predictions.csv'):
                key=(r['service'],split,int(r['delay_months']),r['method'])
                d=r['target_date']
                if d in self.rows[key] or r['split']!=split or r['scored']!='True' or r['eligible']!='True' or r['comparable']!='True': raise RuntimeError("Invalid sealed cohort")
                self.rows[key][d]=r
                count+=1
        if count!=53592 or len(self.decisions)!=11 or len(self.services)!=14: raise RuntimeError("Unexpected sealed cohort")
        self.count_predictions=count
        verify_prior()
    def catalog(self):
        return {"label":LABEL,"services":[{"service":k,"eligible":v['accepted']=='True',"reason":v['reason'],"nomination":self.decisions.get(k,{}).get('nominated_method')} for k,v in self.services.items()],"splits":{s:{"from_date":self.protocol[s+'_start'],"to_date":self.protocol[s+'_end']} for s in ('validation','holdout')},"provenance":self.provenance}
    def replay(self,service,split,delay,model,month):
        if service not in self.services: raise Invalid("Unknown service.")
        if service not in self.decisions: raise Blocked(self.services[service]['reason'])
        d=self.decisions[service]; nomination=d['nominated_method']
        method='seasonal_naive' if model=='baseline' else nomination
        base=self.rows[service,split,delay,'seasonal_naive']; chosen=self.rows[service,split,delay,method]
        keys=sorted(k for k in base if month=="all" or k.startswith(month+"-"))
        if not keys: raise Invalid("Selected month outside sealed split.")
        if not set(keys)<=chosen.keys(): raise RuntimeError("Missing matched target")
        result=[]
        for k in keys:
            a,b=base[k],chosen[k]
            for f in ('actual','target_date','issue_date','information_cutoff','horizon_day','information_gap_days'):
                if a[f]!=b[f]: raise RuntimeError("Misaligned sealed targets")
            result.append(ReplayDay(target_date=k,issue_date=b['issue_date'],information_cutoff=b['information_cutoff'],horizon_day=int(b['horizon_day']),information_gap_days=int(b['information_gap_days']),actual=int(b['actual']),baseline=float(a['prediction']),prediction=float(b['prediction']),absolute_error=float(b['absolute_error']),baseline_absolute_error=float(a['absolute_error']),basis_dates=b['basis_dates'].split('|') if b['basis_dates'] else [],model_sha256=b['model_sha256'] or None,feature_sha256=b['feature_sha256'] or None))
        sensitivity=self.sensitivity.get((service,delay,nomination)) if split=='holdout' else None
        if sensitivity:
            lo=float(sensitivity['lower_2_5_percent']); hi=float(sensitivity['upper_97_5_percent'])
            sensitivity={"lower_percent":lo,"upper_percent":hi,"crosses_zero":lo<=0<=hi,"scope":"Full holdout; descriptive month-block resampling, not a confidence interval."}
        return ReplayReport(label=LABEL,service=service,split=split,delay_months=delay,method=method,nomination=nomination,selected_month=month,from_date=keys[0],to_date=keys[-1],data=result,score=metric(result,'absolute_error'),baseline_score=metric(result,'baseline_absolute_error'),model_decision=d,sensitivity=sensitivity,provenance={**self.provenance,"predictions_sha256":self.prediction_hashes[split]})
    def export(self,report):
        buf=io.StringIO(newline="")
        columns=("label","service","split","delay_months","method","nomination","selected_month","snapshot_date","data_version","protocol_sha256","selection_sha256","predictions_sha256","operational_validity","historical_publication_times","target_date","issue_date","information_cutoff","horizon_day","information_gap_days","actual","baseline","prediction","absolute_error","baseline_absolute_error","basis_dates","model_sha256","feature_sha256")
        wr=csv.DictWriter(buf,fieldnames=columns,extrasaction="ignore");wr.writeheader()
        for day in report.data:
            row={**report.model_dump(exclude={'data','score','baseline_score','sensitivity','model_decision','provenance'}),**report.provenance,**day.model_dump(mode="json")}
            row['basis_dates']="|".join(row['basis_dates'])
            # CSV contains no input-controlled cells; defend against spreadsheet formula injection regardless.
            row={k:("'"+v if isinstance(v,str) and v.startswith(('=','+','-','@','\t','\r')) else v) for k,v in row.items()}
            wr.writerow(row)
        return buf.getvalue()
