"""
Shared Apify API client with automatic multi-token failover.
Delegates token discovery to the central configuration layer (app.utils.config).
Never logs or exposes raw tokens.
"""

import logging
from typing import Any

import httpx

from app.utils.config import get_apify_tokens
from app.utils.security import sanitize_error_message

logger = logging.getLogger(__name__)

_FAILOVER_STATUSES = {401, 402, 403, 429}


async def run_apify_actor_dataset(
    actor_id: str,
    payload: dict[str, Any],
    preferred_env_keys: tuple[str, ...] = (),
    timeout_seconds: float = 90.0,
) -> list[dict]:
    """
    Execute an Apify actor dataset sync call with automatic failover across
    all configured Apify tokens when quota (402), auth (401/403), or rate limits (429) occur.
    """
    tokens = get_apify_tokens(*preferred_env_keys)
    if not tokens:
        raise RuntimeError("No Apify tokens configured in environment")

    apify_url = f"https://api.apify.com/v2/acts/{actor_id}/run-sync-get-dataset-items"
    last_error = "Apify request failed"

    async with httpx.AsyncClient(timeout=timeout_seconds) as client:
        for idx, token in enumerate(tokens, 1):
            try:
                response = await client.post(
                    apify_url,
                    json=payload,
                    headers={"Authorization": f"Bearer {token}"},
                )
            except Exception as req_err:
                last_error = sanitize_error_message(str(req_err))
                logger.warning(f"⚠️ Apify token #{idx}/{len(tokens)} network error: {last_error}")
                continue

            if response.status_code in (200, 201):
                data = response.json()
                return data if isinstance(data, list) else []

            last_error = f"Apify returned status {response.status_code}"
            if response.status_code in _FAILOVER_STATUSES and idx < len(tokens):
                logger.warning(
                    f"⚠️ Apify token #{idx}/{len(tokens)} hit status {response.status_code}; trying next token..."
                )
                continue

            raise RuntimeError(last_error)

    raise RuntimeError(f"All {len(tokens)} Apify token(s) failed: {last_error}")
