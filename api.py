"""ASGI entrypoint for the FraudGuard public/internal API.

Run locally with::

    uvicorn api:app --host 127.0.0.1 --port 8000

The Streamlit dashboard (``app.py``) stays a testing tool; both use the same
``fraudguard.pipeline.run_analysis``.
"""

from __future__ import annotations

from fraudguard.api import create_app
from fraudguard.config import Settings
from fraudguard.logs import configure_logging

_settings = Settings()
configure_logging(_settings.log_dir)
app = create_app(_settings)
