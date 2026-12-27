"""Read-only hosted portfolio wrapper; no live forecasts or user data."""
import asyncio,time
from collections import deque
from fastapi.responses import JSONResponse
from jalur_phase76.app import app
recent=deque()
active=0
@app.middleware("http")
async def public_budget(request,call_next):
    global active
    if request.method not in ("GET","HEAD"):return JSONResponse({"detail":"Read-only"},status_code=405)
    if len(request.url.path)>256 or len(request.url.query)>2048:return JSONResponse({"detail":"Request too long"},status_code=414)
    # One CPU-intensive API request at a time, bounded global call rate.
    if not request.url.path.startswith("/api/"):return await call_next(request)
    now=time.monotonic()
    while recent and recent[0]<now-60:recent.popleft()
    if len(recent)>=90 or active>=2:return JSONResponse({"detail":"Demo busy; retry shortly"},status_code=429,headers={"Retry-After":"2"})
    active+=1;recent.append(now)
    try:return await call_next(request)
    finally:active-=1
