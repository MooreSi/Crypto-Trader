"""Research engines have their own list and no route to live trading."""
from fastapi.testclient import TestClient

from backend.src.api.server import create_app
from backend.src.services.engines import registry

H = {"X-Crypto-Trader": "1"}


def _c():
    return TestClient(create_app(), base_url="http://127.0.0.1:8890")


def test_research_engines_are_listed_apart_from_the_tradable_ones(fake_exchange):
    try:
        c = _c()
        assert "scalp" not in [e["name"] for e in c.get("/api/engines").json()]
        rows = c.get("/api/engines/research").json()
        assert [e["name"] for e in rows] == ["scalp"]
        assert rows[0]["research_only"] is True and rows[0]["live"] is False
        assert rows[0]["interval"] == "5m"
    finally:
        registry.close()


def test_a_research_engine_cannot_be_switched_live(fake_exchange):
    try:
        c = _c()
        assert c.post("/api/engines/scalp/live", json={"on": True}, headers=H).status_code == 404
        assert c.get("/api/engines/research").json()[0]["live"] is False
        # Negative control: the same route does reach a tradable engine.
        assert c.post("/api/engines/breakout/live", json={"on": False}, headers=H).status_code == 200
    finally:
        registry.close()


def test_a_research_engine_can_be_paused_and_read(fake_exchange):
    try:
        c = _c()
        off = c.post("/api/engines/scalp/enabled", json={"on": False}, headers=H)
        assert off.status_code == 200 and off.json()["enabled"] is False
        assert c.get("/api/engines/scalp/signals").json() == []
        assert c.post("/api/engines/scalp/retrain", headers=H).status_code == 200
    finally:
        registry.close()
