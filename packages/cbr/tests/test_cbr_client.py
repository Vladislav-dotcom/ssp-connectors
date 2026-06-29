"""Юнит-тесты парсера XML ЦБ РФ."""

from __future__ import annotations

from datetime import date
from decimal import Decimal

import pytest

from ssp_cbr.client import (
    format_cbr_date,
    parse_cbr_date,
    parse_cbr_decimal,
    parse_dynamic_xml,
    rate_from_record,
)

SAMPLE_XML = """<?xml version="1.0" encoding="windows-1251"?>
<ValCurs ID="R01235">
  <Record Date="03.01.2025">
    <Nominal>1</Nominal>
    <Value>100,5000</Value>
  </Record>
  <Record Date="06.01.2025">
    <Nominal>1</Nominal>
    <Value>101,0000</Value>
  </Record>
</ValCurs>
""".encode("windows-1251")


def test_format_cbr_date():
    assert format_cbr_date(date(2025, 1, 3)) == "03/01/2025"


def test_parse_cbr_date_and_decimal():
    assert parse_cbr_date("03.01.2025") == date(2025, 1, 3)
    assert parse_cbr_decimal("100,5000") == Decimal("100.5000")


def test_rate_from_record():
    assert rate_from_record(1, Decimal("100.5")) == Decimal("100.5")
    assert rate_from_record(10, Decimal("785")) == Decimal("78.5")


def test_parse_dynamic_xml():
    rows = parse_dynamic_xml(SAMPLE_XML)
    assert len(rows) == 2
    assert rows[0]["date"] == date(2025, 1, 3)
    assert rows[0]["rub_per_unit"] == Decimal("100.5")
    assert rows[1]["rub_per_unit"] == Decimal("101")


def test_parse_dynamic_xml_invalid_record_skipped():
    bad = b"""<?xml version="1.0" encoding="windows-1251"?>
<ValCurs><Record Date="bad"><Nominal>x</Nominal><Value>1</Value></Record></ValCurs>"""
    assert parse_dynamic_xml(bad) == []
