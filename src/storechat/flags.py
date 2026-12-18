import logging
import os

import httpx

# Feature flag evaluation via flagd OFREP HTTP API
_FLAGD_HOST = os.environ.get("FLAGD_HOST", "flagd")
_FLAGD_OFREP_PORT = os.environ.get("FLAGD_OFREP_PORT", "8016")
_FLAGD_OFREP_URL = f"http://{_FLAGD_HOST}:{_FLAGD_OFREP_PORT}/ofrep/v1/evaluate/flags"

logger = logging.getLogger(__name__)


def evaluate_flag(flag_key: str, default: bool = False) -> bool:
    try:
        resp = httpx.post(f"{_FLAGD_OFREP_URL}/{flag_key}", json={}, timeout=2)
        if resp.status_code == 200:
            return resp.json().get("value", default)
    except Exception:
        logger.debug("Failed to evaluate flag %s, using default", flag_key)
    return default
