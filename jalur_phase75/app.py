from contextlib import asynccontextmanager
from functools import wraps
from pathlib import Path
from fastapi.responses import HTMLResponse
from fastapi.staticfiles import StaticFiles
from jalur_phase74.app import create_app as phase74
from jalur.integrity import ROOT,verify
STATIC=Path(__file__).resolve().parent/'static'
def verify_photo_gate():
    from jalur.integrity import verify_release as verify_public
    return verify_public()
def create_app():
    app=phase74();before=app.router.lifespan_context
    @asynccontextmanager
    async def life(instance):
        verify_photo_gate()
        async with before(instance):yield
    app.router.lifespan_context=life
    old=next(r for r in app.router.routes if getattr(r,'path',None)=='/')
    app.router.routes.remove(old)
    @wraps(old.endpoint)
    def home(*args,**kwargs):
        html=old.endpoint(*args,**kwargs).body.decode()
        html=html.replace('</head>','<link rel="stylesheet" href="/research-assets/research.css"><script src="/research-assets/research.js" defer></script></head>',1)
        for marker,filename in [('<div class="section-band"><h2 data-i="interpret">','time.html'),('<section id="linked-panel"','desk.html')]:
            if html.count(marker)!=1:raise RuntimeError("Prior shell marker changed")
            html=html.replace(marker,(STATIC/filename).read_text()+marker,1)
        marker='<button data-range="all" data-i="all">All</button>'
        if html.count(marker)!=1:raise RuntimeError("Prior range marker changed")
        html=html.replace(marker,marker+'<button type="button" id="time-open" data-i="timeTab">Time Explorer</button>',1)
        marker='<button data-lab="forecast"'
        if html.count(marker)!=1:raise RuntimeError("Prior analysis marker changed")
        html=html.replace(marker,'<button data-lab="research" aria-pressed="false" data-i="deskTab">Research desk</button>'+marker,1)
        return HTMLResponse(html)
    app.add_api_route('/',home,methods=['GET'],include_in_schema=False)
    app.mount('/research-assets',StaticFiles(directory=STATIC),name='research_assets')
    return app
app=create_app()
