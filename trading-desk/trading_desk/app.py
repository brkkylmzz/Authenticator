"""FastAPI sunucusu + web paneli.  Çalıştırma: uvicorn trading_desk.app:app"""
from __future__ import annotations

import os
from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel

from .config import Settings
from .desk import TradingDesk

STATIC = os.path.join(os.path.dirname(__file__), "static")
desk = TradingDesk(Settings.from_env())


@asynccontextmanager
async def lifespan(_: FastAPI):
    if os.environ.get("DESK_DISABLE_LOOP") != "1":
        desk.start()
    yield
    desk.stop()


app = FastAPI(title="Grok Trading Desk (Paper)", lifespan=lifespan)


class AutoTrade(BaseModel):
    enabled: bool


class ManualOrder(BaseModel):
    symbol: str
    side: str
    notional: float | None = None


@app.get("/")
def index():
    return FileResponse(os.path.join(STATIC, "index.html"))


@app.get("/api/status")
def status():
    return desk.status()


@app.post("/api/tick")
def tick():
    return desk.tick()


@app.post("/api/analyze/{symbol}")
def analyze(symbol: str):
    symbol = symbol.upper()
    if symbol not in desk.s.symbols:
        raise HTTPException(404, "Sembol izleme listesinde değil")
    return desk.analyze_symbol(symbol, trade=False)


@app.post("/api/auto-trade")
def set_auto_trade(body: AutoTrade):
    desk.auto_trade = body.enabled
    return {"auto_trade": desk.auto_trade}


@app.post("/api/order")
def order(body: ManualOrder):
    symbol, side = body.symbol.upper(), body.side.upper()
    price = desk.prices.get(symbol)
    if price is None:
        price = desk.market.candles(symbol, limit=2).price
        desk.prices[symbol] = price
    if side == "BUY":
        notional = body.notional or desk.portfolio.equity(desk.prices) * desk.s.max_position_pct
        trade = desk.portfolio.buy(symbol, price, notional, "[manuel] Kullanıcı emri")
    elif side == "SELL":
        trade = desk.portfolio.sell(symbol, price, "[manuel] Kullanıcı emri")
    else:
        raise HTTPException(400, "side BUY veya SELL olmalı")
    if trade is None:
        raise HTTPException(409, "Emir uygulanamadı (yetersiz bakiye, açık pozisyon var veya pozisyon yok)")
    return trade


@app.post("/api/reset")
def reset():
    desk.portfolio.reset()
    return {"ok": True}
