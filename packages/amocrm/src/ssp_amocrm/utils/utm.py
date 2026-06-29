"""Извлечение UTM-параметров из URL (REFERER Kommo)."""

from __future__ import annotations

import re
from urllib.parse import unquote_plus

_UTM_PARAM_RE = re.compile(r"[?&](?P<param>utm_[a-z_]+)=(?P<value>[^&]*)", re.IGNORECASE)


def extract_utm_param(url: str | None, param: str) -> str | None:
    """Возвращает значение utm_* из query string или None."""
    if not url:
        return None
    needle = param.casefold()
    for match in _UTM_PARAM_RE.finditer(url):
        if match.group("param").casefold() == needle:
            value = unquote_plus(match.group("value")).strip()
            return value or None
    return None
