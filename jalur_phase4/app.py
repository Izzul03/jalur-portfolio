from pathlib import Path
from contextlib import asynccontextmanager
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from jalur_phase3.api import create_phase3_app
from jalur.integrity import ROOT,sha,check

STATIC=Path(__file__).resolve().parent/"static"
def create_app():
    app=create_phase3_app()
    original=app.router.lifespan_context
    @asynccontextmanager
    async def lifespan(instance):
        from jalur.integrity import verify_release
        verify_release()
        async with original(instance):
            yield
    app.router.lifespan_context=lifespan
    @app.middleware("http")
    async def security(request,call_next):
        response=await call_next(request)
        response.headers["Content-Security-Policy"]="default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; font-src 'self'; connect-src 'self'; object-src 'none'; base-uri 'self'; frame-ancestors 'none'"
        response.headers["X-Content-Type-Options"]="nosniff"
        response.headers["Referrer-Policy"]="no-referrer"
        response.headers["X-Frame-Options"]="DENY"
        response.headers["Cache-Control"]="no-store"
        return response
    @app.get("/",include_in_schema=False)
    def home(view:str|None=None, lang:str|None=None, service:str|None=None,
             start:str|None=None,end:str|None=None,grain:str|None=None,
             lab:str|None=None,labService:str|None=None,labPeer:str|None=None,
             labStart:str|None=None,labEnd:str|None=None,labMode:str|None=None,
             calendarMode:str|None=None,labBStart:str|None=None,labBEnd:str|None=None,
             journey:str|None=None,origin:str|None=None,destination:str|None=None,
             odStart:str|None=None,odEnd:str|None=None,odGrain:str|None=None,
             odSide:str|None=None,odBStart:str|None=None,odBEnd:str|None=None,
             notesService:str|None=None):
        # Allowed UI state only. This route serves the same static bytes and never passes
        # query values to HTML, SQL, filesystem or any other service.
        return FileResponse(STATIC/"index.html",media_type="text/html")
    app.mount("/atlas-assets",StaticFiles(directory=STATIC),name="atlas_assets")
    return app
app=create_app()
