"""Ortam değişkenlerinden okunan ayarlar."""
from __future__ import annotations

import os
from dataclasses import dataclass, field


def _load_dotenv(path: str = ".env") -> None:
    """Bağımlılık gerektirmeyen basit .env okuyucu (mevcut değişkenleri ezmez)."""
    if not os.path.exists(path):
        return
    with open(path, encoding="utf-8") as fh:
        for line in fh:
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, value = line.split("=", 1)
            os.environ.setdefault(key.strip(), value.strip())


def _bool(value: str) -> bool:
    return value.strip().lower() in {"1", "true", "yes", "on", "evet"}


@dataclass
class Settings:
    xai_api_key: str = ""
    grok_model: str = "grok-4"
    xai_base_url: str = "https://api.x.ai/v1"
    symbols: list[str] = field(default_factory=lambda: ["BTCUSDT", "ETHUSDT", "EURUSD", "USDTRY"])
    interval: str = "1h"
    starting_balance: float = 10_000.0
    fee_rate: float = 0.001
    max_position_pct: float = 0.25
    min_confidence: float = 0.6
    stop_loss_pct: float = 0.05
    take_profit_pct: float = 0.10
    tick_seconds: int = 300
    auto_trade: bool = False
    state_file: str = "desk_state.json"

    @classmethod
    def from_env(cls) -> "Settings":
        _load_dotenv()
        env = os.environ.get
        return cls(
            xai_api_key=env("XAI_API_KEY", ""),
            grok_model=env("GROK_MODEL", "grok-4"),
            xai_base_url=env("XAI_BASE_URL", "https://api.x.ai/v1"),
            symbols=[s.strip().upper() for s in env("SYMBOLS", "BTCUSDT,ETHUSDT,EURUSD,USDTRY").split(",") if s.strip()],
            interval=env("INTERVAL", "1h"),
            starting_balance=float(env("STARTING_BALANCE", "10000")),
            fee_rate=float(env("FEE_RATE", "0.001")),
            max_position_pct=float(env("MAX_POSITION_PCT", "0.25")),
            min_confidence=float(env("MIN_CONFIDENCE", "0.6")),
            stop_loss_pct=float(env("STOP_LOSS_PCT", "0.05")),
            take_profit_pct=float(env("TAKE_PROFIT_PCT", "0.10")),
            tick_seconds=int(env("TICK_SECONDS", "300")),
            auto_trade=_bool(env("AUTO_TRADE", "false")),
            state_file=env("STATE_FILE", "desk_state.json"),
        )
