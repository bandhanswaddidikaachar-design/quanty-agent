"""Quanty Phone Control plugin entry point.

Registers the 16 ``quanty_phone`` agent tools (Host 1 durable command queue) and ships a FastAPI
dashboard router in ``dashboard/plugin_api.py`` mounted at /api/plugins/quanty-phone-control/.
"""

from __future__ import annotations

import logging

logger = logging.getLogger("quanty-phone-control")

__all__ = ["register"]


def register(ctx) -> None:
    try:
        try:
            from .phone_tools import register_tools
        except ImportError:
            from phone_tools import register_tools  # type: ignore
        register_tools(ctx)
    except Exception:
        logger.warning("quanty-phone-control: failed to register tools", exc_info=True)
