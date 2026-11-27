"""Fiyat olaylarini harici webhook'lara iletir (async, fire-and-forget)."""
import logging

import httpx

logger = logging.getLogger("Trendcord.webhooks")


async def dispatch(db, event: str, payload: dict):
    """DB'den ilgili webhook'lari alir ve POST eder."""
    if not db:
        return
    try:
        hooks = db.get_webhooks_for_event(event)
    except Exception as e:
        logger.warning(f"webhook list error: {e}")
        return
    if not hooks:
        return
    import json
    body = json.dumps(payload, ensure_ascii=False, default=str)
    async with httpx.AsyncClient(timeout=5.0) as client:
        for h in hooks:
            url = h.get("url", "")
            if not url.startswith("https://"):
                continue
            try:
                r = await client.post(
                    url, content=body,
                    headers={"Content-Type": "application/json", "X-Trendcord-Event": event},
                )
                if r.status_code >= 400:
                    logger.warning(f"webhook {url[:60]} -> {r.status_code}")
            except Exception as e:
                logger.warning(f"webhook {url[:60]} error: {str(e)[:80]}")