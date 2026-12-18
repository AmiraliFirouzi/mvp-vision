"""ASGI entrypoint for the standalone classical (VLM-free) API.

Run locally with::

    uvicorn api_no_vlm:app --host 127.0.0.1 --port 8001

Needs no ``.env``, API key or network; uses :class:`OfflineSettings` defaults.
"""

from __future__ import annotations

from fraudguard.logs import configure_logging
from fraudguard.offline_api import create_offline_app
from fraudguard.offline_config import OfflineSettings

_settings = OfflineSettings()
configure_logging(_settings.log_dir)
app = create_offline_app(_settings)
