"""Piyasa verisi: kripto için Binance, forex için Yahoo Finance; erişilemezse simüle veri."""
from __future__ import annotations

import hashlib
import math
import random
import time
from dataclasses import dataclass

import httpx

BINANCE_URL = "https://api.binance.com/api/v3/klines"
YAHOO_URL = "https://query1.finance.yahoo.com/v8/finance/chart/{ticker}"

FIAT = {"USD", "EUR", "GBP", "JPY", "CHF", "AUD", "CAD", "NZD", "TRY", "SEK", "NOK", "CNH", "MXN", "ZAR"}

# Yahoo aralık eşlemesi: interval -> (yahoo interval, range)
_YAHOO_RANGES = {"15m": ("15m", "5d"), "30m": ("30m", "1mo"), "1h": ("60m", "1mo"),
                 "4h": ("60m", "3mo"), "1d": ("1d", "1y")}


def market_of(symbol: str) -> str:
    """'forex' (örn. EURUSD) veya 'crypto' (örn. BTCUSDT)."""
    s = symbol.upper()
    if len(s) == 6 and s[:3] in FIAT and s[3:] in FIAT:
        return "forex"
    return "crypto"


@dataclass
class Candles:
    symbol: str
    closes: list[float]
    volumes: list[float]
    source: str  # "binance", "yahoo" veya "simulated"

    @property
    def price(self) -> float:
        return self.closes[-1]


_BASE_PRICES = {"BTCUSDT": 65_000.0, "ETHUSDT": 3_200.0, "SOLUSDT": 150.0,
                "EURUSD": 1.08, "GBPUSD": 1.27, "USDJPY": 150.0, "USDTRY": 34.0}


def simulated_candles(symbol: str, limit: int = 100) -> Candles:
    """Saat başına deterministik tohumlu rastgele yürüyüş — ağ olmadan demo için."""
    seed = int(hashlib.sha256(f"{symbol}:{int(time.time() // 3600)}".encode()).hexdigest(), 16) % 2**32
    rng = random.Random(seed)
    price = _BASE_PRICES.get(symbol, 100.0)
    vol = 0.002 if market_of(symbol) == "forex" else 0.01  # forex daha az oynak
    closes, volumes = [], []
    for i in range(limit):
        drift = vol * 0.2 * math.sin(i / 15)
        price *= 1 + drift + rng.gauss(0, vol)
        closes.append(round(price, 4))
        volumes.append(abs(rng.gauss(1000, 300)))
    return Candles(symbol, closes, volumes, "simulated")


class MarketData:
    def __init__(self, interval: str = "1h", client: httpx.Client | None = None):
        self.interval = interval
        self.client = client or httpx.Client(timeout=10)

    def candles(self, symbol: str, limit: int = 100) -> Candles:
        fetch = self._forex if market_of(symbol) == "forex" else self._crypto
        try:
            c = fetch(symbol, limit)
            if c and len(c.closes) >= 2:
                return c
        except (httpx.HTTPError, ValueError, KeyError, IndexError, TypeError):
            pass
        return simulated_candles(symbol, limit)

    def _crypto(self, symbol: str, limit: int) -> Candles | None:
        resp = self.client.get(
            BINANCE_URL, params={"symbol": symbol, "interval": self.interval, "limit": limit}
        )
        resp.raise_for_status()
        rows = resp.json()
        return Candles(symbol, [float(r[4]) for r in rows], [float(r[5]) for r in rows], "binance")

    def _forex(self, symbol: str, limit: int) -> Candles | None:
        yi, rng = _YAHOO_RANGES.get(self.interval, ("60m", "1mo"))
        resp = self.client.get(
            YAHOO_URL.format(ticker=f"{symbol}=X"),
            params={"interval": yi, "range": rng},
            headers={"User-Agent": "Mozilla/5.0"},
        )
        resp.raise_for_status()
        result = resp.json()["chart"]["result"][0]
        quote = result["indicators"]["quote"][0]
        closes = quote["close"]
        volumes = quote.get("volume") or [0.0] * len(closes)
        pairs = [(c, v or 0.0) for c, v in zip(closes, volumes) if c is not None][-limit:]
        return Candles(symbol, [float(c) for c, _ in pairs], [float(v) for _, v in pairs], "yahoo")
