"""Additive same-origin Phase 6 shell wrapping the unchanged Phase 4 app."""
from contextlib import asynccontextmanager
from functools import wraps
from pathlib import Path
from typing import Annotated, Literal
from fastapi import Query
from fastapi.responses import HTMLResponse, Response
from fastapi.staticfiles import StaticFiles
from jalur_phase4.app import create_app as phase4, STATIC as OLD
from jalur_phase6.research import Evidence,ReplayReport
STATIC=Path(__file__).resolve().parent/'static'
Split=Literal['validation','holdout']; Delay=Literal['1','2']; Model=Literal['baseline','nominated']
Month=Annotated[str,Query(pattern=r'^(all|20[0-9]{2}-(0[1-9]|1[0-2]))$')]
Service=Annotated[str,Query(pattern=r'^[a-z][a-z0-9_]{0,47}$')]
def create_app():
    app=phase4()
    lifespan=app.router.lifespan_context
    @asynccontextmanager
    async def life(instance):
        instance.state.research=Evidence()
        async with lifespan(instance): yield
    app.router.lifespan_context=life
    old=next(x for x in app.router.routes if getattr(x,'path',None)=='/')
    app.router.routes.remove(old)
    @wraps(old.endpoint)
    def home(*args,**kwargs):
        html=(OLD/'index.html').read_text()
        # One additive subview; original four workspaces and underlying assets stay sealed.
        html=html.replace('</head>','<link rel="stylesheet" href="/forecast-assets/style.css"><script src="/forecast-assets/app.js" defer></script></head>',1)
        html=html.replace('<button data-lab="anomaly" aria-pressed="false" data-i="anomaly">Anomaly review</button>', '<button data-lab="anomaly" aria-pressed="false" data-i="anomaly">Anomaly review</button><button data-lab="forecast" aria-pressed="false" data-i="fcTitle">Forecast Lab</button>',1)
        html=html.replace('<button class="filter-toggle" type="button" data-filter="lab-form"', '<button class="filter-toggle" type="button" data-filter="lab-form"',1)
        marker='</aside></div>\n</section>\n<section id="view-journey"'
        if html.count(marker)!=1: raise RuntimeError("Shell marker changed")
        html=html.replace(marker,'</aside></div>\n'+(STATIC/'panel.html').read_text()+'\n</section>\n<section id="view-journey"',1)
        return HTMLResponse(html)
    app.add_api_route('/',home,methods=['GET'],include_in_schema=False)
    @app.get('/api/v1/research/forecast/catalog')
    def catalog(): return app.state.research.catalog()
    @app.get('/api/v1/research/forecast/replay',response_model=ReplayReport)
    def replay(service:Service,split:Split='holdout',delay_months:Delay='1',model:Model='nominated',month:Month='all'):
        return app.state.research.replay(service,split,int(delay_months),model,month)
    @app.get('/api/v1/research/forecast/export',response_class=Response)
    def export(service:Service,split:Split='holdout',delay_months:Delay='1',model:Model='nominated',month:Month='all'):
        report=app.state.research.replay(service,split,int(delay_months),model,month)
        return Response(app.state.research.export(report),media_type='text/csv',headers={'Content-Disposition':f'attachment; filename="jalur-retrospective-{service}-{split}-{delay_months}-{model}-{month}.csv"'})
    app.mount('/forecast-assets',StaticFiles(directory=STATIC),name='forecast_assets')
    return app
app=create_app()
