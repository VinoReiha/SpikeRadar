#!/usr/bin/env python3
"""
SpikeRadar - paper trading spot berbasis volume spike 15m.

Dijalankan sekali per candle 15m (oleh GitHub Actions). Setiap kali jalan:
  1. Perbarui daftar 40 koin market cap teratas (sekali sehari, dari CoinGecko)
  2. Cek posisi terbuka: kena TP atau SL?
  3. Cari sinyal volume spike di candle 15m terakhir yang sudah close
  4. Buka posisi baru (maks N trade per hari)
  5. Simpan semuanya ke docs/state.json -> dibaca dashboard

Hanya memakai library bawaan Python (tanpa pip install).
"""
import json
import os
import sys
import time
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CFG_PATH = os.path.join(ROOT, "config.json")
STATE_PATH = os.path.join(ROOT, "docs", "state.json")

BINANCE_HOSTS = [
    "https://data-api.binance.vision",  # data pasar publik, tidak diblokir dari server GitHub
    "https://api.binance.com",
    "https://api1.binance.com",
]
COINGECKO = "https://api.coingecko.com/api/v3/coins/markets"
UA = {"User-Agent": "Mozilla/5.0 SpikeRadar/1.0", "Accept": "application/json"}

FALLBACK_UNIVERSE = [
    "BTC", "ETH", "XRP", "BNB", "SOL", "TRX", "DOGE", "ADA", "LINK", "BCH",
    "XLM", "SUI", "AVAX", "LTC", "HBAR", "SHIB", "TON", "DOT", "UNI", "XMR",
    "AAVE", "PEPE", "NEAR", "APT", "ETC", "ICP", "ONDO", "TAO", "POL", "ARB",
    "ATOM", "FIL", "ENA", "VET", "ALGO", "RENDER", "WLD", "SEI", "BONK", "INJ",
]

MAX_EQUITY_POINTS = 2880   # ~30 hari pada interval 15m
MAX_SIGNALS = 200
INTERVAL_MS = 15 * 60 * 1000


# --------------------------------------------------------------------------- util
def log(*a):
    print(datetime.now(timezone.utc).strftime("%H:%M:%S"), *a, flush=True)


def http_json(url, params=None, headers=None, timeout=20, retries=3):
    if params:
        url = url + "?" + urllib.parse.urlencode(params)
    last = None
    for i in range(retries):
        try:
            req = urllib.request.Request(url, headers=headers or UA)
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return json.loads(r.read().decode())
        except Exception as e:  # noqa: BLE001
            last = e
            time.sleep(1.5 * (i + 1))
    raise RuntimeError(f"gagal ambil {url}: {last}")


_good_host = None


def binance(path, params=None):
    global _good_host
    hosts = [_good_host] + BINANCE_HOSTS if _good_host else BINANCE_HOSTS
    last = None
    for h in hosts:
        try:
            data = http_json(h + path, params, retries=2)
            _good_host = h
            return data
        except Exception as e:  # noqa: BLE001
            last = e
    raise RuntimeError(f"semua host Binance gagal: {last}")


def day_key(ms, tz_hours):
    return (datetime.fromtimestamp(ms / 1000, timezone.utc) + timedelta(hours=tz_hours)).strftime("%Y-%m-%d")


def r(x, n=8):
    return float(f"{x:.{n}g}")


# --------------------------------------------------------------------------- state
def new_state(cfg):
    return {
        "versi": 1,
        "dibuat": int(time.time() * 1000),
        "config": cfg,
        "kas": float(cfg["modal_awal"]),
        "universe": [],
        "universe_tanggal": "",
        "posisi": [],
        "riwayat": [],
        "sinyal": [],
        "pasar": [],
        "equity": [],
        "candle_terakhir_dicek": {},
        "scan_terakhir": 0,
        "status": "baru dibuat",
        "next_id": 1,
    }


def load_state(cfg):
    if os.environ.get("RESET") == "1" or not os.path.exists(STATE_PATH):
        log("state baru (reset atau belum ada)")
        return new_state(cfg)
    with open(STATE_PATH) as f:
        st = json.load(f)
    st["config"] = cfg  # aturan selalu mengikuti config.json terbaru
    return st


def save_state(st):
    tmp = STATE_PATH + ".tmp"
    with open(tmp, "w") as f:
        json.dump(st, f, separators=(",", ":"))
    os.replace(tmp, STATE_PATH)


# --------------------------------------------------------------------------- universe
def refresh_universe(st, cfg, now_ms):
    today = day_key(now_ms, cfg["zona_waktu_jam"])
    if st["universe"] and st["universe_tanggal"] == today:
        return
    excl = {s.upper() for s in cfg["kecualikan"]}
    try:
        # pair yang masih aktif diperdagangkan (pair delisting tetap muncul di ticker tapi datanya basi)
        tickers = binance("/api/v3/ticker/24hr", {"type": "MINI"})
        usdt_pairs = {t["symbol"] for t in tickers if t["symbol"].endswith("USDT")
                      and int(t.get("closeTime", 0)) > now_ms - 3 * 3600 * 1000
                      and float(t.get("quoteVolume", 0)) > 0}
    except Exception as e:  # noqa: BLE001
        log("gagal ambil daftar pair Binance:", e)
        if not st["universe"]:
            st["universe"] = [{"koin": c, "symbol": c + "USDT", "rank": i + 1} for i, c in enumerate(FALLBACK_UNIVERSE)]
        return
    try:
        coins = []
        for page in (1, 2):
            coins += http_json(COINGECKO, {"vs_currency": "usd", "order": "market_cap_desc",
                                           "per_page": 100, "page": page})
            time.sleep(2)
        uni = []
        for c in coins:
            sym = (c.get("symbol") or "").upper()
            pair = sym + "USDT"
            if sym in excl or pair not in usdt_pairs or any(u["symbol"] == pair for u in uni):
                continue
            px, ch = c.get("current_price") or 0, c.get("price_change_percentage_24h") or 0
            if 0.97 <= px <= 1.03 and abs(ch) < 1.5:   # stablecoin yang tidak ada di daftar pengecualian
                continue
            uni.append({"koin": sym, "symbol": pair, "rank": c.get("market_cap_rank"),
                        "nama": c.get("name"), "mcap": c.get("market_cap")})
            if len(uni) >= cfg["jumlah_koin"]:
                break
        if len(uni) >= 10:
            st["universe"] = uni
            st["universe_tanggal"] = today
            log(f"universe diperbarui: {len(uni)} koin")
            return
    except Exception as e:  # noqa: BLE001
        log("gagal ambil market cap CoinGecko:", e)
    if not st["universe"]:
        st["universe"] = [{"koin": c, "symbol": c + "USDT", "rank": i + 1}
                          for i, c in enumerate(FALLBACK_UNIVERSE) if c + "USDT" in usdt_pairs][: cfg["jumlah_koin"]]
        log("pakai daftar koin cadangan")


# --------------------------------------------------------------------------- data
def get_klines(symbol, interval, limit):
    rows = binance("/api/v3/klines", {"symbol": symbol, "interval": interval, "limit": limit})
    return [{"t": int(k[0]), "o": float(k[1]), "h": float(k[2]), "l": float(k[3]),
             "c": float(k[4]), "v": float(k[5]), "ct": int(k[6]), "qv": float(k[7])} for k in rows]


# --------------------------------------------------------------------------- trading
def close_position(st, pos, price, waktu, alasan, fee):
    proceeds = pos["qty"] * price
    exit_fee = proceeds * fee
    st["kas"] += proceeds - exit_fee
    pnl = proceeds - exit_fee - pos["modal"] - pos["fee_masuk"]
    trade = dict(pos)
    trade.update({
        "harga_keluar": r(price), "waktu_keluar": waktu, "alasan": alasan,
        "fee_keluar": round(exit_fee, 4), "pnl": round(pnl, 4),
        "pnl_pct": round(pnl / pos["modal"] * 100, 3),
    })
    st["riwayat"].insert(0, trade)
    log(f"TUTUP {pos['symbol']} {alasan} @ {price} pnl {pnl:+.2f}")


def get_1m_since(symbol, start_ms, now_ms):
    """Candle 1 menit sejak start_ms (bisa beberapa halaman kalau lama tidak dicek)."""
    out, cursor = [], start_ms
    for _ in range(10):
        rows = binance("/api/v3/klines", {"symbol": symbol, "interval": "1m",
                                         "startTime": cursor, "limit": 1000})
        if not rows:
            break
        out += [{"t": int(k[0]), "o": float(k[1]), "h": float(k[2]), "l": float(k[3]),
                 "c": float(k[4]), "ct": int(k[6])} for k in rows]
        if len(rows) < 1000:
            break
        cursor = int(rows[-1][0]) + 60000
    return out


def manage_positions(st, cfg, now_ms):
    """Cek TP/SL pakai candle 1 menit sejak terakhir dicek, supaya urutan harga akurat."""
    fee = cfg["fee_pct"] / 100
    still_open = []
    for pos in st["posisi"]:
        start = max(pos["waktu_masuk"] // 60000 * 60000 + 60000, pos.get("cek_sampai", 0) + 60000)
        try:
            kl = get_1m_since(pos["symbol"], start, now_ms) if start <= now_ms else []
        except Exception as e:  # noqa: BLE001
            log("gagal cek posisi", pos["symbol"], e)
            still_open.append(pos)
            continue
        closed = False
        for k in kl:
            if k["o"] <= pos["sl"]:      # gap turun melewati SL
                close_position(st, pos, k["o"], k["t"], "SL", fee); closed = True; break
            if k["o"] >= pos["tp"]:      # gap naik melewati TP
                close_position(st, pos, k["o"], k["t"], "TP", fee); closed = True; break
            if k["l"] <= pos["sl"]:      # TP & SL di menit yang sama -> anggap SL (konservatif)
                close_position(st, pos, pos["sl"], min(k["ct"], now_ms), "SL", fee); closed = True; break
            if k["h"] >= pos["tp"]:
                close_position(st, pos, pos["tp"], min(k["ct"], now_ms), "TP", fee); closed = True; break
            if k["ct"] < now_ms:
                pos["cek_sampai"] = k["t"]
        if not closed:
            if kl:
                pos["harga_terakhir"] = r(kl[-1]["c"])
            still_open.append(pos)
    st["posisi"] = still_open


def trades_today(st, cfg, now_ms):
    today = day_key(now_ms, cfg["zona_waktu_jam"])
    tz = cfg["zona_waktu_jam"]
    return sum(1 for p in st["posisi"] + st["riwayat"] if day_key(p["waktu_masuk"], tz) == today)


def scan(st, cfg, now_ms):
    n = cfg["periode_rata_volume"]
    mult = 1 + cfg["spike_pct"] / 100
    klines_map, market, signals = {}, [], []
    syms = [u["symbol"] for u in st["universe"]]
    for sym in syms:
        try:
            kl = get_klines(sym, cfg["timeframe"], n + 5)
        except Exception as e:  # noqa: BLE001
            log("skip", sym, e)
            continue
        klines_map[sym] = kl
        closed = [k for k in kl if k["ct"] < now_ms]
        if len(closed) < n + 1 or closed[-1]["ct"] < now_ms - 2 * INTERVAL_MS:   # data basi
            continue
        sig = closed[-1]
        prev = closed[-1 - n:-1]
        avg = sum(k["v"] for k in prev) / n
        ratio = sig["v"] / avg if avg > 0 else 0
        chg = (sig["c"] - sig["o"]) / sig["o"] * 100 if sig["o"] else 0
        price = kl[-1]["c"]
        uni = next((u for u in st["universe"] if u["symbol"] == sym), None)
        if uni:
            market.append({"symbol": sym, "koin": uni["koin"], "rank": uni.get("rank"),
                           "harga": r(price), "rasio": round(ratio, 3), "chg": round(chg, 3),
                           "candle": sig["t"]})
        if not uni:
            continue
        if st["candle_terakhir_dicek"].get(sym, 0) >= sig["t"]:
            continue
        st["candle_terakhir_dicek"][sym] = sig["t"]
        green = sig["c"] > sig["o"]
        if ratio >= mult and (green or not cfg["wajib_candle_hijau"]):
            signals.append({"symbol": sym, "koin": uni["koin"], "rasio": round(ratio, 3),
                            "chg": round(chg, 3), "candle": sig["t"], "harga": price,
                            "vol": sig["v"], "avg": avg})
    return klines_map, market, signals


def open_positions(st, cfg, signals, now_ms):
    fee = cfg["fee_pct"] / 100
    size = float(cfg["ukuran_posisi"])
    held = {p["symbol"] for p in st["posisi"]}
    count = trades_today(st, cfg, now_ms)
    for s in sorted(signals, key=lambda x: -x["rasio"]):   # spike terbesar diprioritaskan
        status = "dieksekusi"
        if s["symbol"] in held:
            status = "dilewati: posisi sudah terbuka"
        elif count >= cfg["maks_trade_per_hari"]:
            status = f"dilewati: batas {cfg['maks_trade_per_hari']} trade/hari"
        elif st["kas"] < size * (1 + fee):
            status = "dilewati: kas tidak cukup"
        if status == "dieksekusi":
            price = s["harga"]
            entry_fee = size * fee
            st["kas"] -= size + entry_fee
            pos = {
                "id": st["next_id"], "symbol": s["symbol"], "koin": s["koin"],
                "harga_masuk": r(price), "qty": size / price, "modal": size,
                "fee_masuk": round(entry_fee, 4),
                "tp": r(price * (1 + cfg["take_profit_pct"] / 100)),
                "sl": r(price * (1 - cfg["stop_loss_pct"] / 100)),
                "waktu_masuk": now_ms, "rasio_volume": s["rasio"], "candle_sinyal": s["candle"],
                "harga_terakhir": r(price),
            }
            st["next_id"] += 1
            st["posisi"].append(pos)
            held.add(s["symbol"])
            count += 1
            log(f"BUKA {s['symbol']} @ {price} (volume {s['rasio']:.2f}x)")
        st["sinyal"].insert(0, {"waktu": now_ms, "symbol": s["symbol"], "koin": s["koin"],
                                "rasio": s["rasio"], "chg": s["chg"], "harga": r(s["harga"]),
                                "candle": s["candle"], "status": status})
    del st["sinyal"][MAX_SIGNALS:]


def equity_now(st):
    return st["kas"] + sum(p["qty"] * p.get("harga_terakhir", p["harga_masuk"]) for p in st["posisi"])


# --------------------------------------------------------------------------- main
def main():
    with open(CFG_PATH) as f:
        cfg = json.load(f)
    st = load_state(cfg)
    now_ms = int(time.time() * 1000)
    try:
        refresh_universe(st, cfg, now_ms)
        klines_map, market, signals = scan(st, cfg, now_ms)
        manage_positions(st, cfg, now_ms)
        open_positions(st, cfg, signals, now_ms)
        if market:
            st["pasar"] = sorted(market, key=lambda m: m["rank"] or 999)
        st["status"] = f"ok - {len(klines_map)} koin dipindai, {len(signals)} sinyal"
    except Exception as e:  # noqa: BLE001
        st["status"] = f"error: {e}"
        log("ERROR", e)
    st["scan_terakhir"] = now_ms
    st["equity"].append([now_ms, round(equity_now(st), 2)])
    del st["equity"][:-MAX_EQUITY_POINTS]
    st["kas"] = round(st["kas"], 6)
    save_state(st)
    log(st["status"], f"| kas {st['kas']:.2f} | posisi {len(st['posisi'])}")
    return 0 if not st["status"].startswith("error") else 1


if __name__ == "__main__":
    sys.exit(main())


