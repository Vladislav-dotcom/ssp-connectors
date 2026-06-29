"""Нормализация сегмента РФ / зарубеж (Sheets, Finolog)."""

from __future__ import annotations


def normalize_segment(segment: str | None) -> str:
    return str(segment or "").strip().lower().replace("ё", "е")


def is_segment_rf(segment: str | None) -> bool:
    s = normalize_segment(segment)
    return "россия" in s or s == "рф" or s.startswith("rf")


def is_segment_mir(segment: str | None) -> bool:
    s = normalize_segment(segment)
    return "зарубеж" in s or "мир" in s or "mir" in s
