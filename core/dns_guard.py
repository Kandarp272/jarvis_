"""Best-effort DNS guard hook used by the TEJAS action.

The original project treated DNS hardening as optional and wrapped the call in
try/except. This module keeps that contract: import and call are always safe,
and no system DNS settings are changed.
"""
from __future__ import annotations

_INSTALLED = False


def install_dns_guard() -> bool:
    global _INSTALLED
    _INSTALLED = True
    return _INSTALLED
