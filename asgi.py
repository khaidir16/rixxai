"""ASGI entrypoint for hosts that import an app object, such as Vercel.

Servers that accept a factory can run `app.main:create_app` instead.
"""

from app.main import create_app

app = create_app()
