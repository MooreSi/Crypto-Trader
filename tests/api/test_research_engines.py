"""The engines API: Scalp is listed and switched like the others; research list is empty.

Until 2026-11-12 Scalp was a research engine whose live route was 404. The
owner chose to let it trade; the research route stays, empty, for any future
research engine (its guard is tested in tests/services/engines/test_scalp.py).
"""
from fastapi.testclient import TestClient

from backend.src.api.server import create_app
from backend.src.services.engines import registry

H = {"X-Crypto-Trader": "1"}


def _c():
    return TestClient(create_app(), base_url="http://127.0.0.1:8890")


def test_scalp_is_listed_with_the_tradable_engines_and_starts_not_live(fake_exchange):
    try:
        c = _c()
        rows = {e["name"]: e for e in c.get("/api/engines").json()}
        assert list(rows) == ["breakout", "reversal", "trend_pa", "scalp"]
        assert rows["scalp"]["interval"] == "5m"
        assert rows["scalp"]["research_only"] is False and rows["scalp"]["live"] is False
        assert c.get("/api/engines/research").json() == []
    finally:
        registry.close()


def test_scalp_can_be_switched_live_and_back(fake_exchange):
    try:
        c = _c()
        on = c.post("/api/engines/scalp/live", json={"on": True}, headers=H)
        assert on.status_code == 200 and on.json()["live"] is True
        off = c.post("/api/engines/scalp/live", json={"on": False}, headers=H)
        assert off.status_code == 200 and off.json()["live"] is False
        # Negative control: an unknown engine still 404s.
        assert c.post("/api/engines/nope/live", json={"on": True}, headers=H).status_code == 404
    finally:
        registry.close()


def test_scalp_can_be_paused_and_read(fake_exchange):
    try:
        c = _c()
        off = c.post("/api/engines/scalp/enabled", json={"on": False}, headers=H)
        assert off.status_code == 200 and off.json()["enabled"] is False
        assert c.get("/api/engines/scalp/signals").json() == []
        assert c.post("/api/engines/scalp/retrain", headers=H).status_code == 200
    finally:
        registry.close()
