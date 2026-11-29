"""Grok (xAI) ile sinyal üretimi + API anahtarı yoksa kural tabanlı yedek."""
from __future__ import annotations

import json
import re
from dataclasses import asdict, dataclass

import httpx

SYSTEM_PROMPT = """Sen disiplinli bir trading masası analistisin (kripto ve forex).
Sana bir sembolün piyasa türü, teknik gösterge özeti ve mevcut pozisyon bilgisi verilecek.
Sadece şu JSON formatında yanıt ver, başka hiçbir şey yazma:
{"action": "BUY" | "SELL" | "HOLD", "confidence": 0.0-1.0, "reasoning": "kısa Türkçe gerekçe"}
Kurallar: belirsizlikte HOLD seç; pozisyon yokken SELL verme; aşırı alımda (RSI>75) alım yapma.
Forex paritelerinde oynaklığın düşük olduğunu, makro/merkez bankası etkilerini göz önünde bulundur.
Sadece long (alım) pozisyon açılabilir; SELL mevcut pozisyonu kapatır."""


@dataclass
class Signal:
    symbol: str
    action: str
    confidence: float
    reasoning: str
    source: str  # "grok" veya "rules"

    def to_dict(self) -> dict:
        return asdict(self)


def _normalize(symbol: str, data: dict, source: str) -> Signal:
    action = str(data.get("action", "HOLD")).upper()
    if action not in {"BUY", "SELL", "HOLD"}:
        action = "HOLD"
    try:
        confidence = float(data.get("confidence", 0))
    except (TypeError, ValueError):
        confidence = 0.0
    confidence = max(0.0, min(1.0, confidence))
    return Signal(symbol, action, confidence, str(data.get("reasoning", ""))[:500], source)


def parse_response(symbol: str, text: str) -> Signal:
    """Model çıktısından JSON nesnesini çıkarır (kod bloğu içinde olsa bile)."""
    match = re.search(r"\{.*\}", text, re.DOTALL)
    if not match:
        return Signal(symbol, "HOLD", 0.0, "Yanıt çözümlenemedi", "grok")
    try:
        return _normalize(symbol, json.loads(match.group(0)), "grok")
    except json.JSONDecodeError:
        return Signal(symbol, "HOLD", 0.0, "Geçersiz JSON", "grok")


def rule_based_signal(symbol: str, ind: dict, has_position: bool) -> Signal:
    """Basit EMA kesişimi + RSI + MACD stratejisi."""
    rsi, macd = ind.get("rsi14"), ind.get("macd")
    ema12, ema26 = ind.get("ema12"), ind.get("ema26")
    if None in (rsi, macd, ema12, ema26):
        return Signal(symbol, "HOLD", 0.0, "Yetersiz veri", "rules")
    bullish = ema12 > ema26 and macd["histogram"] > 0
    bearish = ema12 < ema26 and macd["histogram"] < 0
    if bullish and rsi < 70 and not has_position:
        conf = 0.6 + min(0.3, (70 - rsi) / 100)
        return Signal(symbol, "BUY", round(conf, 2), f"EMA12>EMA26, MACD pozitif, RSI {rsi:.1f}", "rules")
    if has_position and (bearish or rsi > 80):
        return Signal(symbol, "SELL", 0.7, f"Trend zayıfladı / aşırı alım (RSI {rsi:.1f})", "rules")
    return Signal(symbol, "HOLD", 0.5, f"Net sinyal yok (RSI {rsi:.1f})", "rules")


class GrokAnalyst:
    def __init__(self, api_key: str, model: str, base_url: str, client: httpx.Client | None = None):
        self.api_key = api_key
        self.model = model
        self.base_url = base_url.rstrip("/")
        self.client = client or httpx.Client(timeout=60)
        self.last_error: str | None = None

    @property
    def enabled(self) -> bool:
        return bool(self.api_key)

    def analyze(self, symbol: str, indicators: dict, position: dict | None, market: str = "crypto") -> Signal:
        if not self.enabled:
            return rule_based_signal(symbol, indicators, position is not None)
        user_msg = json.dumps(
            {"symbol": symbol, "market": market, "indicators": indicators, "open_position": position}, default=str
        )
        try:
            resp = self.client.post(
                f"{self.base_url}/chat/completions",
                headers={"Authorization": f"Bearer {self.api_key}"},
                json={
                    "model": self.model,
                    "temperature": 0.2,
                    "messages": [
                        {"role": "system", "content": SYSTEM_PROMPT},
                        {"role": "user", "content": user_msg},
                    ],
                },
            )
            resp.raise_for_status()
            text = resp.json()["choices"][0]["message"]["content"]
            self.last_error = None
            return parse_response(symbol, text)
        except (httpx.HTTPError, KeyError, IndexError, ValueError) as exc:
            self.last_error = f"{type(exc).__name__}: {exc}"
            sig = rule_based_signal(symbol, indicators, position is not None)
            sig.reasoning = f"[Grok hatası, yedek strateji] {sig.reasoning}"
            return sig
