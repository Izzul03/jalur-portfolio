from contextlib import asynccontextmanager
from functools import wraps
from pathlib import Path
from fastapi.responses import HTMLResponse
from fastapi.staticfiles import StaticFiles
from jalur_phase72.app import create_app as phase72
from jalur.integrity import ROOT,verify
STATIC=Path(__file__).resolve().parent/'static'
def verify_map():
    from jalur.integrity import verify_release as verify_public
    return verify_public()
def create_app():
    app=phase72();before=app.router.lifespan_context
    @asynccontextmanager
    async def life(instance):
        verify_map()
        async with before(instance):yield
    app.router.lifespan_context=life
    old=next(r for r in app.router.routes if getattr(r,'path',None)=='/')
    app.router.routes.remove(old)
    @wraps(old.endpoint)
    def home(*args,**kwargs):
        html=old.endpoint(*args,**kwargs).body.decode()
        html=html.replace('</head>','<link rel="stylesheet" href="/linked-assets/interaction.css"><script src="/linked-assets/interaction.js" defer></script></head>',1)
        inserts=[
          ('<div id="ov-status"','bounds.html'),
          ('<section id="forecast-panel"','linked.html'),
          ('<div id="map-selected">','builder.html')]
        for marker,file in inserts:
            if html.count(marker)!=1:raise RuntimeError("Prior shell marker changed")
            html=html.replace(marker,(STATIC/file).read_text()+marker,1)
        marker='<button data-lab="forecast"'
        if html.count(marker)!=1:raise RuntimeError("Prior Lab bar changed")
        html=html.replace(marker,'<button data-lab="linked" aria-pressed="false" data-i="linkTab">Linked review</button>'+marker,1)
        return HTMLResponse(html)
    app.add_api_route('/',home,methods=['GET'],include_in_schema=False)
    app.mount('/linked-assets',StaticFiles(directory=STATIC),name='linked_assets')
    return app
app=create_app()
