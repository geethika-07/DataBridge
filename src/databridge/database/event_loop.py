"""Event-loop policy compatibility for psycopg async on Windows (AD-007)."""

from __future__ import annotations

import asyncio
import sys


def configure_event_loop_policy() -> None:
    """Select Windows' selector loop before asyncio starts (AD-007)."""
    if sys.platform != "win32":
        return

    policy_type = getattr(asyncio, "WindowsSelectorEventLoopPolicy", None)
    if policy_type is None:
        raise RuntimeError("Windows selector event-loop policy is unavailable.")
    asyncio.set_event_loop_policy(policy_type())
