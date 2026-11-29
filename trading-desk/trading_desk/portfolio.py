"""Paper trading portföyü: sanal bakiye, pozisyonlar, işlem geçmişi."""
from __future__ import annotations

import json
import os
import threading
import time
from dataclasses import asdict, dataclass, field


@dataclass
class Position:
    symbol: str
    qty: float
    entry_price: float
    opened_at: float


@dataclass
class Trade:
    symbol: str
    side: str
    qty: float
    price: float
    fee: float
    pnl: float | None
    reason: str
    timestamp: float = field(default_factory=time.time)


class Portfolio:
    def __init__(self, starting_balance: float, fee_rate: float, state_file: str | None = None):
        self.starting_balance = starting_balance
        self.fee_rate = fee_rate
        self.state_file = state_file
        self.cash = starting_balance
        self.positions: dict[str, Position] = {}
        self.trades: list[Trade] = []
        self._lock = threading.RLock()
        self._load()

    # --- kalıcılık ---
    def _load(self) -> None:
        if not self.state_file or not os.path.exists(self.state_file):
            return
        with open(self.state_file, encoding="utf-8") as fh:
            data = json.load(fh)
        self.cash = data["cash"]
        self.positions = {k: Position(**v) for k, v in data["positions"].items()}
        self.trades = [Trade(**t) for t in data["trades"]]

    def save(self) -> None:
        if not self.state_file:
            return
        with self._lock:
            data = {
                "cash": self.cash,
                "positions": {k: asdict(v) for k, v in self.positions.items()},
                "trades": [asdict(t) for t in self.trades],
            }
        tmp = self.state_file + ".tmp"
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(data, fh, indent=2)
        os.replace(tmp, self.state_file)

    def reset(self) -> None:
        with self._lock:
            self.cash = self.starting_balance
            self.positions.clear()
            self.trades.clear()
        self.save()

    # --- işlemler ---
    def buy(self, symbol: str, price: float, notional: float, reason: str) -> Trade | None:
        with self._lock:
            if symbol in self.positions or price <= 0:
                return None
            notional = min(notional, self.cash / (1 + self.fee_rate))
            if notional < 1:
                return None
            fee = notional * self.fee_rate
            qty = notional / price
            self.cash -= notional + fee
            self.positions[symbol] = Position(symbol, qty, price, time.time())
            trade = Trade(symbol, "BUY", qty, price, fee, None, reason)
            self.trades.append(trade)
        self.save()
        return trade

    def sell(self, symbol: str, price: float, reason: str) -> Trade | None:
        with self._lock:
            pos = self.positions.pop(symbol, None)
            if pos is None:
                return None
            gross = pos.qty * price
            fee = gross * self.fee_rate
            entry_cost = pos.qty * pos.entry_price * (1 + self.fee_rate)
            pnl = gross - fee - entry_cost
            self.cash += gross - fee
            trade = Trade(symbol, "SELL", pos.qty, price, fee, pnl, reason)
            self.trades.append(trade)
        self.save()
        return trade

    # --- raporlama ---
    def equity(self, prices: dict[str, float]) -> float:
        with self._lock:
            return self.cash + sum(p.qty * prices.get(s, p.entry_price) for s, p in self.positions.items())

    def snapshot(self, prices: dict[str, float]) -> dict:
        with self._lock:
            positions = []
            for s, p in self.positions.items():
                cur = prices.get(s, p.entry_price)
                positions.append({
                    **asdict(p),
                    "current_price": cur,
                    "value": p.qty * cur,
                    "unrealized_pnl": p.qty * (cur - p.entry_price),
                    "unrealized_pct": cur / p.entry_price - 1,
                })
            closed = [t for t in self.trades if t.pnl is not None]
            wins = sum(1 for t in closed if t.pnl > 0)
            equity = self.equity(prices)
            return {
                "cash": self.cash,
                "equity": equity,
                "starting_balance": self.starting_balance,
                "total_return_pct": equity / self.starting_balance - 1,
                "realized_pnl": sum(t.pnl for t in closed),
                "win_rate": wins / len(closed) if closed else None,
                "positions": positions,
                "trades": [asdict(t) for t in reversed(self.trades[-50:])],
            }
