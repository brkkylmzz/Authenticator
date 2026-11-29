"""Trading masası: veri → gösterge → Grok sinyali → risk kontrolü → paper emir."""
from __future__ import annotations

import threading
import time
from dataclasses import asdict

from .config import Settings
from .grok import GrokAnalyst, Signal
from .indicators import summarize
from .market import MarketData, market_of
from .portfolio import Portfolio


class TradingDesk:
    def __init__(self, settings: Settings, market: MarketData | None = None,
                 analyst: GrokAnalyst | None = None, portfolio: Portfolio | None = None):
        self.s = settings
        self.market = market or MarketData(settings.interval)
        self.analyst = analyst or GrokAnalyst(settings.xai_api_key, settings.grok_model, settings.xai_base_url)
        self.portfolio = portfolio or Portfolio(settings.starting_balance, settings.fee_rate, settings.state_file)
        self.auto_trade = settings.auto_trade
        self.prices: dict[str, float] = {}
        self.signals: dict[str, dict] = {}
        self.indicators: dict[str, dict] = {}
        self.data_source: dict[str, str] = {}
        self.last_tick: float | None = None
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    # --- risk kuralları ---
    def _risk_exit(self, symbol: str, price: float) -> str | None:
        pos = self.portfolio.positions.get(symbol)
        if not pos:
            return None
        change = price / pos.entry_price - 1
        if change <= -self.s.stop_loss_pct:
            return f"Stop-loss tetiklendi ({change:.2%})"
        if change >= self.s.take_profit_pct:
            return f"Take-profit tetiklendi ({change:.2%})"
        return None

    def execute(self, signal: Signal, price: float) -> dict | None:
        """Risk filtrelerinden geçen sinyali paper emre dönüştürür."""
        if signal.confidence < self.s.min_confidence:
            return None
        if signal.action == "BUY":
            equity = self.portfolio.equity(self.prices)
            notional = equity * self.s.max_position_pct * signal.confidence
            trade = self.portfolio.buy(signal.symbol, price, notional, f"[{signal.source}] {signal.reasoning}")
        elif signal.action == "SELL":
            trade = self.portfolio.sell(signal.symbol, price, f"[{signal.source}] {signal.reasoning}")
        else:
            return None
        return asdict(trade) if trade else None

    def analyze_symbol(self, symbol: str, trade: bool | None = None) -> dict:
        trade = self.auto_trade if trade is None else trade
        candles = self.market.candles(symbol)
        price = candles.price
        ind = summarize(candles.closes, candles.volumes)
        with self._lock:
            self.prices[symbol] = price
            self.indicators[symbol] = ind
            self.data_source[symbol] = candles.source

        executed = None
        exit_reason = self._risk_exit(symbol, price)
        if exit_reason:
            signal = Signal(symbol, "SELL", 1.0, exit_reason, "risk")
            t = self.portfolio.sell(symbol, price, f"[risk] {exit_reason}")
            executed = asdict(t) if t else None
        else:
            pos = self.portfolio.positions.get(symbol)
            signal = self.analyst.analyze(symbol, ind, asdict(pos) if pos else None, market_of(symbol))
            if trade:
                executed = self.execute(signal, price)

        result = {**signal.to_dict(), "market": market_of(symbol), "price": price, "executed": executed, "at": time.time()}
        with self._lock:
            self.signals[symbol] = result
        return result

    def tick(self) -> list[dict]:
        results = [self.analyze_symbol(s) for s in self.s.symbols]
        self.last_tick = time.time()
        return results

    # --- arka plan döngüsü ---
    def _loop(self) -> None:
        while not self._stop.is_set():
            try:
                self.tick()
            except Exception as exc:  # döngünün ölmemesi için
                print(f"[desk] tick hatası: {exc}")
            self._stop.wait(self.s.tick_seconds)

    def start(self) -> None:
        if self._thread and self._thread.is_alive():
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._loop, daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()

    def status(self) -> dict:
        with self._lock:
            return {
                "auto_trade": self.auto_trade,
                "grok_enabled": self.analyst.enabled,
                "grok_model": self.s.grok_model,
                "grok_last_error": self.analyst.last_error,
                "symbols": self.s.symbols,
                "interval": self.s.interval,
                "last_tick": self.last_tick,
                "tick_seconds": self.s.tick_seconds,
                "signals": dict(self.signals),
                "indicators": dict(self.indicators),
                "data_source": dict(self.data_source),
                "risk": {
                    "max_position_pct": self.s.max_position_pct,
                    "min_confidence": self.s.min_confidence,
                    "stop_loss_pct": self.s.stop_loss_pct,
                    "take_profit_pct": self.s.take_profit_pct,
                },
                "portfolio": self.portfolio.snapshot(self.prices),
            }
