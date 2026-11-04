"""Engines page: status, toggles, signals, retrain."""
from __future__ import annotations

from backend.src.services.engines import registry


def _engine(name: str):
    """A tradable engine. The live route uses this alone, so research engines 404 there."""
    engines = registry.get()
    if name not in engines:
        raise KeyError(name)
    return engines[name]


def _any_engine(name: str):
    research = registry.research()
    return research[name] if name in research else _engine(name)


def list_status() -> list[dict]:
    return [e.status() for e in registry.get().values()]


def list_research() -> list[dict]:
    return [e.status() for e in registry.research().values()]


def set_enabled(name: str, on: bool) -> dict:
    _any_engine(name).set_enabled(on)
    return _any_engine(name).status()


def set_live(name: str, on: bool) -> dict:
    _engine(name).set_live(on)
    return _engine(name).status()


def signals(name: str, limit: int) -> list[dict]:
    return _any_engine(name).store.recent(limit)


def retrain(name: str) -> dict:
    return _any_engine(name).maybe_retrain(force=True) or {}
