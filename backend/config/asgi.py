"""
ASGI entrypoint: FastAPI serves /api/*, Django serves everything else (e.g. /admin/).

Run with:  uv run uvicorn config.asgi:application --reload
"""

import os

from django.core.asgi import get_asgi_application

os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'config.settings')

# Django must be initialised before importing anything that touches the ORM.
django_app = get_asgi_application()

from fastapi.middleware.cors import CORSMiddleware  # noqa: E402

from django.conf import settings  # noqa: E402
from parsing.api import app as fastapi_app  # noqa: E402

fastapi_app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.CORS_ALLOWED_ORIGINS,
    allow_methods=['*'],
    allow_headers=['*'],
)

# Routes declared on FastAPI win; unmatched paths fall through to Django.
fastapi_app.mount('/', django_app)

application = fastapi_app
