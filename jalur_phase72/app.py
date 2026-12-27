"""Additive contemporary station atlas over prior sealed local app."""
from contextlib import asynccontextmanager
from functools import wraps
from pathlib import Path
from fastapi.responses import HTMLResponse,Response
from fastapi.staticfiles import StaticFiles
from jalur_phase71.app import create_app as phase71
from jalur.integrity import ROOT,verify
DEST=Path(__file__).resolve().parent/"static"/"station-atlas.json"
STATIC=Path(__file__).resolve().parent/'static'
def verify_visual():
    from jalur.integrity import verify_release as verify_public
    return verify_public()
def create_app():
    app=phase71();before=app.router.lifespan_context
    @asynccontextmanager
    async def life(instance):
        verify_visual()
        data=DEST.read_bytes()
        instance.state.station_atlas=data
        async with before(instance):yield
    app.router.lifespan_context=life
    old=next(r for r in app.router.routes if getattr(r,'path',None)=='/')
    app.router.routes.remove(old)
    @wraps(old.endpoint)
    def home(*args,**kwargs):
        html=old.endpoint(*args,**kwargs).body.decode()
        html=html.replace('</head>','<link rel="stylesheet" href="/station-assets/atlas.css"><script src="/station-assets/atlas.js" defer></script></head>',1)
        marker='<div class="subnav" role="group" aria-label="Journey mode">'
        if html.count(marker)!=1:raise RuntimeError("Journey marker changed")
        html=html.replace(marker,(STATIC/'panel.html').read_text()+marker,1)
        return HTMLResponse(html)
    app.add_api_route('/',home,methods=['GET'],include_in_schema=False)
    @app.get('/station-assets/station-atlas.json',include_in_schema=False)
    def station_data():return Response(app.state.station_atlas,media_type='application/json')
    app.mount('/station-assets',StaticFiles(directory=STATIC),name='station_assets')
    return app
app=create_app()
