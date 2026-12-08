"""scripts/check_freshness.py — garde-fous de supervision continue (P4)."""

import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

import check_freshness as freshness  # noqa: E402


def _iso(dt):
    return dt.isoformat().replace("+00:00", "Z")


def test_check_ifs_passes_when_run_is_recent(monkeypatch):
    fresh = _iso(datetime.now(UTC) - timedelta(hours=1))
    monkeypatch.setattr(freshness.DATA, "latest_run", lambda: fresh)
    assert freshness.check_ifs(max_age_minutes=420) is None


def test_check_ifs_flags_a_stale_run(monkeypatch):
    stale = _iso(datetime.now(UTC) - timedelta(hours=10))
    monkeypatch.setattr(freshness.DATA, "latest_run", lambda: stale)
    issue = freshness.check_ifs(max_age_minutes=420)
    assert issue is not None
    assert "IFS" in issue


def test_check_wave_flags_a_stale_run(monkeypatch):
    stale = _iso(datetime.now(UTC) - timedelta(hours=20))
    monkeypatch.setattr(freshness.DATA, "latest_wave_run", lambda: stale)
    issue = freshness.check_wave(max_age_minutes=900)
    assert issue is not None
    assert "Houle" in issue


def test_main_exits_nonzero_and_names_the_stale_source(monkeypatch, capsys):
    monkeypatch.setattr(
        freshness.DATA, "latest_run", lambda: _iso(datetime.now(UTC) - timedelta(hours=10))
    )
    monkeypatch.setattr(
        freshness.DATA, "latest_wave_run", lambda: _iso(datetime.now(UTC) - timedelta(hours=1))
    )
    monkeypatch.setattr(freshness.DATA, "satellite_catalogue", lambda: [])
    code = freshness.main(["--max-age-ifs-minutes", "420"])
    assert code == 1
    captured = capsys.readouterr()
    assert "IFS" in captured.err
    assert "Satellite" in captured.err


def test_main_exits_zero_when_everything_is_fresh(monkeypatch, capsys):
    now = _iso(datetime.now(UTC))
    monkeypatch.setattr(freshness.DATA, "latest_run", lambda: now)
    monkeypatch.setattr(freshness.DATA, "latest_wave_run", lambda: now)

    class _Product:
        times = (now,)

    monkeypatch.setattr(freshness.DATA, "satellite_catalogue", lambda: [_Product()])
    code = freshness.main([])
    assert code == 0
    assert "OK" in capsys.readouterr().out


def test_a_source_exception_is_reported_not_swallowed(monkeypatch, capsys):
    def boom():
        raise RuntimeError("réseau indisponible")

    monkeypatch.setattr(freshness.DATA, "latest_run", boom)
    monkeypatch.setattr(freshness.DATA, "latest_wave_run", lambda: _iso(datetime.now(UTC)))
    monkeypatch.setattr(freshness.DATA, "satellite_catalogue", lambda: [])
    code = freshness.main([])
    assert code == 1
    assert "IFS" in capsys.readouterr().err
