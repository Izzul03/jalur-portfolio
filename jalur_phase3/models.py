from datetime import date
from typing import Generic, Literal, TypeVar
from jalur.models import Model, Meta
T=TypeVar("T")
class AnalyticsMeta(Meta):
    analytics_version:str
    method_id:str
    method_version:str
    method_policy:str
class AnalyticsResponse(Model, Generic[T]):
    meta: AnalyticsMeta
    data:list[T]
class ServiceBucket(Model):
    start:date; end:date; calendar_days:int; full_bucket:bool
    reported_days:int; reported_percent:float; eligible_days:int; comparable_days:int
    missing_days:int; held_days:int; regimes:list[str]; published_value:int|None
    comparable_trips:int|None; rolling_7_comparable_days:int; rolling_28_comparable_days:int
    rolling_7_mean_trips:float|None; rolling_28_mean_trips:float|None; status:Literal["READY","NO_DATA","RESTRICTED"]
class ODBucket(Model):
    start:date; end:date; calendar_days:int; full_bucket:bool
    reported_days:int; reported_percent:float; comparable_days:int; held_days:int
    missing_days:int; regimes:list[str]; published_value:int|None; published_subtotal:int|None
    status:Literal["NO_DATA","RESTRICTED"]
class CalendarBin(Model):
    category:int; month:int|None; weekday:int|None; calendar_days:int; reported_days:int; comparable_days:int
    mean_trips:float|None; median_trips:float|None; q25_trips:float|None; q75_trips:float|None
    status:Literal["READY","INSUFFICIENT_COMPARABILITY"]
class Anomaly(Model):
    day:date; published_trips:int|None; regime:str
    baseline_count:int; baseline_dates:list[date]; baseline_median:float|None
    mad:float|None; score:float|None; flagged:bool
    status:Literal["NO_DATA","HELD","INSUFFICIENT_BASELINE","ZERO_MAD_EQUAL","ZERO_MAD_CHANGE","FLAGGED","WITHIN_THRESHOLD"]
class ODChange(Model):
    origin:str; destination:str; a_published_trips:int; b_published_trips:int
    difference_trips:int; change_percent:float
class Finding(Model):
    id:str; text:str; evidence_endpoint:str; values:dict[str,int|float|str|None]
class Method(Model):
    id:str; version:str; grain:str; policy:str
class Methods(Model):
    analytics_version:str; data_version:str; methods:list[Method]
