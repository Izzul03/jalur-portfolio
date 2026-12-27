from functools import wraps
from contextlib import asynccontextmanager
from pathlib import Path
from fastapi.responses import HTMLResponse,Response
from fastapi.staticfiles import StaticFiles
from jalur_phase73.app import create_app as phase73
from jalur.integrity import ROOT,verify,sha
STATIC=Path(__file__).resolve().parent/'static'
PHOTO=STATIC/'rapidkl-kl-sentral.jpg'
PHOTO_SHA='3c7c1b498f393f0581304a1cd77c5b4345b7917271eb928c60131a95b70665f4'
def verify_interaction():
    from jalur.integrity import verify_release as verify_public
    return verify_public()
def photo_bytes():
    import hashlib
    try:data=PHOTO.read_bytes()
    except OSError:return None
    return data if hashlib.sha256(data).hexdigest()==PHOTO_SHA and data.startswith(b'\xff\xd8') else None
def create_app():
    app=phase73();before=app.router.lifespan_context
    @asynccontextmanager
    async def life(instance):
        verify_interaction();instance.state.hero_photo=photo_bytes()
        async with before(instance):yield
    app.router.lifespan_context=life
    old=next(r for r in app.router.routes if getattr(r,'path',None)=='/')
    app.router.routes.remove(old)
    @wraps(old.endpoint)
    def home(*args,**kwargs):
        html=old.endpoint(*args,**kwargs).body.decode()
        if app.state.hero_photo is not None:
            html=html.replace('</head>','<link rel="stylesheet" href="/photo-assets/photo.css"><script src="/photo-assets/photo.js" defer></script></head>',1)
            marker='<img src="/magazine-assets/station.svg" alt="" width="900" height="530">'
            if html.count(marker)!=1:raise RuntimeError("Prior hero marker changed")
            html=html.replace(marker,'<img id="archival-rail-photo" src="/photo-assets/rapidkl-kl-sentral.jpg" alt="" width="1280" height="853">',1)
            html=html.replace('<figcaption data-i="magIllustration">ILLUSTRATION · NOT A ROUTE MAP</figcaption>','<figcaption data-i="magIllustration">ARCHIVAL PHOTOGRAPH · 6 NOV 2023</figcaption>',1)
            marker='</header>\n\n <div class="workspace-grid">'
            if marker not in html:raise RuntimeError("Prior overview header marker changed")
            html=html.replace(marker,'</header>\n'+(STATIC/'credit.html').read_text()+'\n <div class="workspace-grid">',1)
        return HTMLResponse(html)
    app.add_api_route('/',home,methods=['GET'],include_in_schema=False)
    @app.get('/photo-assets/rapidkl-kl-sentral.jpg',include_in_schema=False)
    def photograph():
        if app.state.hero_photo is None:return Response(status_code=404)
        return Response(app.state.hero_photo,media_type='image/jpeg')
    app.mount('/photo-assets',StaticFiles(directory=STATIC),name='photo_assets')
    return app
app=create_app()
