from contextlib import asynccontextmanager
from functools import wraps
from pathlib import Path
import hashlib
from fastapi.responses import HTMLResponse, Response
from fastapi.staticfiles import StaticFiles
from jalur_phase75.app import create_app as phase75
from jalur.integrity import ROOT, verify

STATIC = Path(__file__).resolve().parent / 'static'
ART = STATIC / 'rail-editorial.png'
ART_SHA = '72d8153ee49a025fd68165d6a319fa63abddc922245c798510425e4efdeab5b9'

def verify_prior():
    from jalur.integrity import verify_release as verify_public
    return verify_public()

def art_bytes():
    try:
        data = ART.read_bytes()
    except OSError:
        return None
    return data if data.startswith(b'\x89PNG\r\n\x1a\n') and hashlib.sha256(data).hexdigest() == ART_SHA else None

def create_app():
    app = phase75()
    before = app.router.lifespan_context
    @asynccontextmanager
    async def life(instance):
        verify_prior()
        instance.state.hero_art = art_bytes()
        async with before(instance):
            yield
    app.router.lifespan_context = life
    old = next(r for r in app.router.routes if getattr(r, 'path', None) == '/')
    app.router.routes.remove(old)

    @wraps(old.endpoint)
    def home(*args, **kwargs):
        html = old.endpoint(*args, **kwargs).body.decode()
        if app.state.hero_art is not None and app.state.hero_photo is not None:
            replacements = {
                '/photo-assets/photo.js': '/editorial-assets/credit.js',
                'src="/photo-assets/rapidkl-kl-sentral.jpg" alt="" width="1280" height="853"': 'src="/editorial-assets/rail-editorial.png" alt="" width="1536" height="1024"',
                'ARCHIVAL PHOTOGRAPH · 6 NOV 2023': 'ILLUSTRATION FROM 2023 PHOTO',
                'Photograph: Khairil Yusof (Kaerumy), CC BY 4.0, 2023': 'AI-stylized adaptation of Khairil Yusof (Kaerumy), 2023 · CC BY 4.0',
                'Archival photograph, not current operating conditions.': 'Decorative illustration, not a map or current conditions.',
            }
            for old_text, new_text in replacements.items():
                if html.count(old_text) != 1:
                    raise RuntimeError('Prior editorial marker changed')
                html = html.replace(old_text, new_text, 1)
        return HTMLResponse(html)
    app.add_api_route('/', home, methods=['GET'], include_in_schema=False)
    @app.get('/editorial-assets/rail-editorial.png', include_in_schema=False)
    def editorial():
        data = app.state.hero_art
        return Response(data, media_type='image/png') if data else Response(status_code=404)
    app.mount('/editorial-assets', StaticFiles(directory=STATIC), name='editorial_assets')
    return app
app = create_app()
