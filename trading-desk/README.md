# 🤖 Grok Trading Desk (Paper Trading)

xAI **Grok** destekli, **kripto + forex** için sanal (paper) trading masası.
Gerçek para kullanılmaz; hiçbir çıktı yatırım tavsiyesi değildir.

## Nasıl çalışır?

```
Piyasa verisi ──► Göstergeler ──► Grok analisti ──► Risk filtresi ──► Paper emir ──► Portföy
(Binance/Yahoo)   (RSI, MACD,     (BUY/SELL/HOLD    (min güven,        (komisyon      (JSON'a
 ya da simüle)     EMA, SMA)       + güven + gerekçe) SL/TP, boyut)      dahil)         kaydedilir)
```

| Piyasa | Örnek sembol | Veri kaynağı |
|---|---|---|
| Kripto | `BTCUSDT`, `ETHUSDT`, `SOLUSDT` | Binance public API (anahtar gerekmez) |
| Forex  | `EURUSD`, `GBPUSD`, `USDJPY`, `USDTRY` | Yahoo Finance (`EURUSD=X`) |

Veri kaynağına ulaşılamazsa simüle veri kullanılır (panelde "Veri: simulated" yazar).
`XAI_API_KEY` yoksa ya da Grok hata verirse kural tabanlı yedek strateji (EMA kesişimi + MACD + RSI) devreye girer.

## Kurulum

```bash
cd trading-desk
pip install -r requirements.txt
cp .env.example .env        # XAI_API_KEY ve sembolleri düzenleyin
uvicorn trading_desk.app:app --port 8000
```

Tarayıcıda <http://localhost:8000> adresini açın.

## Risk kuralları (`.env`)

| Değişken | Varsayılan | Açıklama |
|---|---|---|
| `MIN_CONFIDENCE` | 0.6 | Bu güvenin altındaki sinyaller işleme dönüşmez |
| `MAX_POSITION_PCT` | 0.25 | Tek pozisyonun toplam varlığa oranı (güvenle çarpılır) |
| `STOP_LOSS_PCT` / `TAKE_PROFIT_PCT` | 0.05 / 0.10 | Otomatik çıkış seviyeleri |
| `FEE_RATE` | 0.001 | İşlem başına komisyon/spread |
| `AUTO_TRADE` | false | Kapalıyken sinyaller sadece gösterilir |
| `TICK_SECONDS` | 300 | Arka plan analiz aralığı |

Notlar:
- Sadece long pozisyon açılır; `SELL` açık pozisyonu kapatır.
- Hesap para birimi USD'dir; pozisyon değeri getiri oranı üzerinden hesaplanır
  (`USDTRY` gibi USD bazlı paritelerde bu bir yaklaşımdır).

## API

| Uç nokta | Açıklama |
|---|---|
| `GET /api/status` | Sinyaller, göstergeler, portföy |
| `POST /api/tick` | Tüm sembolleri şimdi analiz et |
| `POST /api/analyze/{symbol}` | Tek sembol analizi (işlem yapmaz) |
| `POST /api/auto-trade` | `{"enabled": true}` |
| `POST /api/order` | Manuel emir: `{"symbol": "EURUSD", "side": "BUY"}` |
| `POST /api/reset` | Portföyü sıfırla |

## Test

```bash
python -m pytest -q
```
