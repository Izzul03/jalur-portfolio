from functools import wraps
from pathlib import Path
from contextlib import asynccontextmanager
from fastapi.responses import HTMLResponse
from fastapi.staticfiles import StaticFiles
from jalur_phase6.app import create_app as phase6
from jalur.integrity import ROOT,verify
STATIC=Path(__file__).resolve().parent/'static'
def verify_release():
    from jalur.integrity import verify_release as verify_public
    return verify_public()
def create_app():
    app=phase6()
    before=app.router.lifespan_context
    @asynccontextmanager
    async def lifespan(instance):
        verify_release()
        async with before(instance):yield
    app.router.lifespan_context=lifespan
    old=next(r for r in app.router.routes if getattr(r,'path',None)=='/')
    app.router.routes.remove(old)
    @wraps(old.endpoint)
    def home(*args,**kwargs):
        html=old.endpoint(*args,**kwargs).body.decode()
        html=html.replace('</head>','<link rel="stylesheet" href="/magazine-assets/magazine.css"><script src="/magazine-assets/magazine.js" defer></script></head>',1)
        oldhero='<header class="page-title"><div><span class="eyebrow"><b>01</b> / <span data-i="overall">PUBLISHED RIDERSHIP</span></span><h1 data-i="homeTitle">How Malaysia moves.</h1><p data-i="homeIntro">A day-by-day atlas of recorded journeys, one service at a time.</p></div><div class="scope"><span class="route-symbol">MY</span><span data-i="scopeHeadline">14 published services<br>2019–30 Nov 2026</span></div></header>'
        newhero=(STATIC/'hero.html').read_text()
        if html.count(oldhero)!=1:raise RuntimeError("Sealed overview marker changed")
        html=html.replace(oldhero,newhero,1)
        return HTMLResponse(html)
    app.add_api_route('/',home,methods=['GET'],include_in_schema=False)
    app.mount('/magazine-assets',StaticFiles(directory=STATIC),name='magazine_assets')
    return app
app=create_app()
