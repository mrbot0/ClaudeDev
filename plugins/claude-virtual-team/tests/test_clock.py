import pytest

from cvt.clock import iso, now, parse_iso
from cvt.errors import CvtError


def test_now_reads_env(monkeypatch):
    monkeypatch.setenv("CVT_NOW", "2026-10-17T10:00:00+02:00")
    assert iso(now()) == "2026-10-17T10:00:00+02:00"


def test_now_without_env_is_aware(monkeypatch):
    monkeypatch.delenv("CVT_NOW", raising=False)
    assert now().tzinfo is not None


def test_parse_iso_rejects_naive():
    with pytest.raises(CvtError) as e:
        parse_iso("2026-10-17T10:00:00")
    assert e.value.code == "SCHEMA_INVALID"


def test_parse_iso_rejects_garbage():
    with pytest.raises(CvtError) as e:
        parse_iso("ieri")
    assert e.value.code == "SCHEMA_INVALID"


def test_parse_iso_accepts_z_and_offset():
    assert iso(parse_iso("2026-10-17T08:00:00Z")) == "2026-10-17T08:00:00+00:00"
    assert iso(parse_iso("2026-10-17T10:00:00+02:00")) == "2026-10-17T10:00:00+02:00"


def test_iso_drops_microseconds():
    dt = parse_iso("2026-10-17T10:00:00.789+02:00")
    assert iso(dt) == "2026-10-17T10:00:00+02:00"


def test_now_naive_env_rejected(monkeypatch):
    monkeypatch.setenv("CVT_NOW", "2026-10-17T10:00:00")
    with pytest.raises(CvtError):
        now()
