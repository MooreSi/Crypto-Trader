"""The engines, built once, each with its own database and model.

| engine    | interval | higher timeframe |
|-----------|----------|------------------|
| breakout  | 15m      | -                |
| reversal  | 15m      | 1d (prior day)   |
| trend_pa  | 1h       | 4h               |
| scalp     | 5m       | -                |

Scalp was research-only until 2026-11-12, when the owner chose to let it
trade. It keeps its own tracking costs and 2-hour hold, and its live switch
starts OFF like every engine's. It is last in the list so it cycles after the
others and cannot spend the candle budget ahead of them.

**Research engines** (`research()`) are built and cycled the same way but
kept out of `get()`, which is the list behind `/api/engines` and the live
toggle. They cannot reach the executor. There are none at present.

Signals and models are keyed by the MARKET DATA they were computed from, not
by the network orders go to: paper and mainnet both read mainnet prices, so
they share `<engine>_mainnet.db` and `models/mainnet/`, and research carries
over when you move from paper to real money. Testnet prices are their own
market (thin, sometimes far from mainnet), so testnet research is kept apart
and never trains a mainnet model.
"""
from __future__ import annotations

import threading
from typing import Optional

from backend.src import config
from backend.src.services.breakout import generator as breakout
from backend.src.services.engines.service import EngineService
from backend.src.services.engines.signal_repo import SignalStore
from backend.src.services.ml.features import BASE_FEATURES
from backend.src.services.ml.model import EngineModel
from backend.src.services.reversal import generator as reversal
from backend.src.services.scalp import generator as scalp
from backend.src.services.trend_pa import generator as trend_pa

_SPECS = (
    ("breakout", "15m", None, breakout),
    ("reversal", "15m", "1d", reversal),
    ("trend_pa", "1h", "4h", trend_pa),
    ("scalp", "5m", None, scalp),
)
#: Engines whose tracking charges more than the taker fee or gives up sooner.
_COSTS = {"scalp": {"fee_rate": scalp.COST_RATE, "max_bars": scalp.MAX_HOLD_BARS}}

_lock = threading.Lock()
_engines: Optional[dict[str, EngineService]] = None
_research: Optional[dict[str, EngineService]] = None


def data_source(network: str) -> str:
    return "testnet" if network == "testnet" else "mainnet"


def _parts(name: str, module) -> tuple[SignalStore, EngineModel]:
    source = data_source(str(config.get("network")))
    store = SignalStore(config.db_path(f"{name}_{source}.db"))
    names = BASE_FEATURES + tuple(module.EXTRA_FEATURES)
    model = EngineModel(name, names, config.MODELS_DIR / source)
    model.load()
    return store, model


def build() -> dict[str, EngineService]:
    out = {}
    for name, interval, htf, module in _SPECS:
        store, model = _parts(name, module)
        out[name] = EngineService(name, interval, module.generate, module.EXTRA_FEATURES, store,
                                  model, htf, getattr(module, "accept", None),
                                  **_COSTS.get(name, {}))
    return out


def build_research() -> dict[str, EngineService]:
    return {}


def get() -> dict[str, EngineService]:
    """The engines that can be switched live."""
    global _engines
    with _lock:
        if _engines is None:
            _engines = build()
        return _engines


def research() -> dict[str, EngineService]:
    """The engines that only ever record signals."""
    global _research
    with _lock:
        if _research is None:
            _research = build_research()
        return _research


def close() -> None:
    global _engines, _research
    with _lock:
        for eng in (*(_engines or {}).values(), *(_research or {}).values()):
            eng.store.close()
        _engines = None
        _research = None
