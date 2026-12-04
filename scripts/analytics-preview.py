"""Loopback-only public assets for isolated analytics browser tests.

The browser suite mocks every private API. Lifespan is disabled deliberately:
this preview neither opens a database nor runs assessment workers.
"""

import uvicorn

from ontoreview_web.app import create_app
from ontoreview_web.settings import Settings

settings = Settings(
    database_url="postgresql://unused@127.0.0.1/unused",
    session_secret="analytics-browser-test-only-" * 2,
    public_origins=["http://127.0.0.1:4202"],
)
uvicorn.run(create_app(settings), host="127.0.0.1", port=4202, lifespan="off")
