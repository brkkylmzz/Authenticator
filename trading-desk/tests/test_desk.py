import json

import httpx
import pytest

from trading_desk.config import Settings
from trading_desk.desk import TradingDesk
from trading_desk.grok import GrokAnalyst, Signal, parse_response, rule_based_signal
from trading_desk.indicators import ema, macd, rsi, sma
from trading_desk.market import Candles, simulated_candles
from trading_desk.portfolio import Portfolio


# --- göstergeler ---
def test_sma_and_ema():
    vals = [1, 2, 3, 4, 5]
    assert sma(vals, 5) == 3
    assert sma(vals, 6) is None
    assert ema([5.0] * 30, 12) == pytest.approx(5.0)


def test_rsi_extremes():
    assert rsi([float(i) for i in range(30)]) == 100.0
    assert rsi([float(30 - i) for i in range(30)]) == pytest.approx(0.0)


def test_macd_uptrend_positive():
    m = macd([float(i) for i in range(60)])
    assert m["macd"] > 0


# --- Grok yanıt çözümleme ---
def test_parse_response_codeblock():
    text = '```json\n{"action": "buy", "confidence": 1.7, "reasoning": "trend"}\n```'
    s = parse_response("BTCUSDT", text)
    assert s.action == "BUY" and s.confidence == 1.0 and s.source == "grok"


def test_parse_response_garbage_is_hold():
    assert parse_response("BTCUSDT", "bilmiyorum").action == "HOLD"
    assert parse_response("BTCUSDT", '{"action": "MOON"}').action == "HOLD"


def test_rule_based_buy_on_uptrend():
    closes = [100 + i * 0.5 + (i % 3) for i in range(80)]
    from trading_desk.indicators import summarize
    s = rule_based_signal("X", summarize(closes), has_position=False)
    assert s.action in {"BUY", "HOLD"}


def test_grok_analyst_calls_api():
    def handler(request: httpx.Request):
        body = json.loads(request.content)
        assert request.headers["authorization"] == "Bearer key"
        assert body["model"] == "grok-test"
        content = '{"action":"BUY","confidence":0.8,"reasoning":"ok"}'
        return httpx.Response(200, json={"choices": [{"message": {"content": content}}]})

    client = httpx.Client(transport=httpx.MockTransport(handler))
    a = GrokAnalyst("key", "grok-test", "https://api.x.ai/v1", client)
    s = a.analyze("BTCUSDT", {"price": 1}, None)
    assert (s.action, s.confidence, s.source) == ("BUY", 0.8, "grok")


def test_grok_analyst_falls_back_on_error():
    client = httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(500)))
    a = GrokAnalyst("key", "m", "https://api.x.ai/v1", client)
    s = a.analyze("BTCUSDT", {"price": 1}, None)
    assert s.source == "rules" and a.last_error


# --- portföy ---
def test_portfolio_round_trip(tmp_path):
    f = str(tmp_path / "state.json")
    p = Portfolio(1000, 0.001, f)
    assert p.buy("BTC", 100, 500, "t")
    assert p.buy("BTC", 100, 500, "t") is None  # çift pozisyon yok
    t = p.sell("BTC", 110, "t")
    assert t.pnl == pytest.approx(5 * 110 * 0.999 - 500 * 1.001, rel=1e-6)
    reloaded = Portfolio(1000, 0.001, f)
    assert reloaded.cash == pytest.approx(p.cash) and len(reloaded.trades) == 2


def test_portfolio_never_overspends():
    p = Portfolio(100, 0.001)
    p.buy("A", 10, 10_000, "t")
    assert p.cash >= -1e-9


# --- masa ---
class FakeMarket:
    def __init__(self, price):
        self.price = price

    def candles(self, symbol, limit=100):
        c = simulated_candles(symbol, limit)
        c.closes[-1] = self.price
        return c


class FixedAnalyst:
    enabled, last_error = True, None

    def __init__(self, action, conf):
        self.action, self.conf = action, conf

    def analyze(self, symbol, ind, pos, market="crypto"):
        return Signal(symbol, self.action, self.conf, "test", "grok")


def make_desk(action="BUY", conf=0.9, price=100.0):
    s = Settings(symbols=["BTCUSDT"], auto_trade=True, state_file="")
    return TradingDesk(s, FakeMarket(price), FixedAnalyst(action, conf), Portfolio(10_000, 0.001))


def test_desk_executes_confident_buy():
    d = make_desk()
    r = d.tick()[0]
    assert r["executed"]["side"] == "BUY"
    assert "BTCUSDT" in d.portfolio.positions


def test_desk_skips_low_confidence():
    d = make_desk(conf=0.3)
    assert d.tick()[0]["executed"] is None


def test_desk_stop_loss():
    d = make_desk()
    d.tick()
    d.market.price = 90.0  # -%10
    r = d.tick()[0]
    assert r["source"] == "risk" and "BTCUSDT" not in d.portfolio.positions


def test_api_endpoints(monkeypatch, tmp_path):
    monkeypatch.setenv("DESK_DISABLE_LOOP", "1")
    monkeypatch.setenv("STATE_FILE", str(tmp_path / "s.json"))
    from fastapi.testclient import TestClient
    from trading_desk import app as app_module

    app_module.desk = make_desk()
    with TestClient(app_module.app) as c:
        assert c.get("/").status_code == 200
        assert c.post("/api/tick").status_code == 200
        st = c.get("/api/status").json()
        assert st["portfolio"]["positions"]
        assert c.post("/api/order", json={"symbol": "BTCUSDT", "side": "SELL"}).status_code == 200
        assert c.post("/api/order", json={"symbol": "BTCUSDT", "side": "SELL"}).status_code == 409


# --- forex ---
def test_market_of():
    from trading_desk.market import market_of
    assert market_of("EURUSD") == "forex" and market_of("usdtry") == "forex"
    assert market_of("BTCUSDT") == "crypto" and market_of("ETHBTC") == "crypto"


def test_forex_uses_yahoo():
    from trading_desk.market import MarketData

    def handler(request: httpx.Request):
        assert "EURUSD=X" in str(request.url)
        return httpx.Response(200, json={"chart": {"result": [{"indicators": {"quote": [
            {"close": [1.08, None, 1.09, 1.1], "volume": [0, 0, 0, 0]}]}}]}})

    md = MarketData("1h", httpx.Client(transport=httpx.MockTransport(handler)))
    c = md.candles("EURUSD")
    assert c.source == "yahoo" and c.closes == [1.08, 1.09, 1.1]


def test_forex_falls_back_to_simulated():
    from trading_desk.market import MarketData
    md = MarketData("1h", httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(503))))
    c = md.candles("GBPUSD")
    assert c.source == "simulated" and 1.0 < c.price < 1.6
