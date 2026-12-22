#!/usr/bin/env python3
"""Backtest 3 (terakhir): timeframe 4h, hanya beli saat tren harian BTC naik.
Hanya membaca data; tidak mengubah paper trading.

Tren naik = candle harian BTC terakhir yang SUDAH close berada di atas EMA50 harian.
Data: 4 periode x 180 hari (P1 paling lama, P4 terbaru).

SYARAT LOLOS (ditetapkan sebelum hasil dilihat):
  1. rata-rata per trade seluruh periode positif
  2. minimal 3 periode punya >= 30 trade, dan SEMUA periode seperti itu positif
  3. rata-rata per trade lebih baik daripada beli acak dengan filter & TP/SL yang sama
"""
import json, os, time, urllib.request
from concurrent.futures import ThreadPoolExecutor

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
S = json.load(open(os.path.join(ROOT, "docs", "state.json")))
SYMS = [u["symbol"] for u in S["universe"]]
H4, DAY = 4 * 3600000, 86400000
END = S["scan_terakhir"] // DAY * DAY
BEGIN = END - 720 * DAY
FEE = 0.001


def get(sym, interval="4h", step=H4, start=BEGIN - 20 * DAY):
    out, cur = [], start
    while cur < END:
        url = (f"https://data-api.binance.vision/api/v3/klines?symbol={sym}&interval={interval}"
               f"&startTime={cur}&endTime={END-1}&limit=1000")
        rows = None
        for i in range(5):
            try:
                rows = json.load(urllib.request.urlopen(url, timeout=30))
                break
            except Exception:  # noqa: BLE001
                time.sleep(2 * (i + 1))
        if rows is None:
            print("gagal ambil", sym, "- koin dilewati")
            return []
        if not rows:
            break
        out += [(k[0], float(k[1]), float(k[2]), float(k[3]), float(k[4]), float(k[5])) for k in rows]
        cur = rows[-1][0] + step
    return out


def uptrend_days(daily):
    """{waktu buka hari: True jika close hari itu di atas EMA50}."""
    out, ema = {}, None
    for i, row in enumerate(daily):
        c = row[4]
        ema = c if ema is None else ema + 2 / 51 * (c - ema)
        out[row[0]] = i >= 50 and c > ema
    return out


def is_up(up, t):
    """t = waktu buka candle sinyal 4h; hanya memakai hari yang sudah close saat sinyal selesai."""
    return up.get((t + H4) // DAY * DAY - DAY, False)


def ratios(k):
    r, s = [0] * len(k), 0.0
    for i, row in enumerate(k):
        if i >= 20:
            r[i] = row[5] / (s / 20) if s > 0 else 0
            s -= k[i - 20][5]
        s += row[5]
    return r


def exit_trade(k, start, entry, tp, sl, first_sl_only):
    """(pnl $ per posisi $100, indeks candle keluar). TP & SL satu candle = SL.
    Posisi yang belum selesai di akhir data ditutup di harga close terakhir."""
    T, L = entry * (1 + tp / 100), entry * (1 - sl / 100)
    x, j = k[-1][4], len(k) - 1
    for i in range(start, len(k)):
        _, o, h, l, c, _ = k[i]
        if i > start and (o <= L or o >= T):
            x, j = o, i
        elif l <= L:
            x, j = L, i
        elif h >= T and not (first_sl_only and i == start):
            x, j = T, i
        else:
            continue
        break
    gross = 100 / entry * x
    return gross - 100 - 100 * FEE - gross * FEE, j


def simulate(series, up, mode, mult, tp, sl):
    res = []
    for k, rat in series:
        busy = -1
        for i in range(20, len(k) - 1):
            t, o, h, l, c, _ = k[i]
            if t < BEGIN or i <= busy or not is_up(up, t):
                continue
            if mode == "acak":
                if i % 11:
                    continue
            elif rat[i] < mult:
                continue
            if mode in ("kejar", "pullback") and c <= o:
                continue
            if mode == "pantul" and not c < o * 0.99:
                continue
            if mode == "pullback":
                limit = (h + l) / 2
                fill = next((j for j in range(i + 1, min(i + 5, len(k))) if k[j][3] < limit), None)
                if fill is None:
                    busy = i + 4
                    continue
                out = exit_trade(k, fill, min(k[fill][1], limit), tp, sl, True)
            else:
                out = exit_trade(k, i + 1, k[i + 1][1], tp, sl, False)
            res.append((t, out[0]))
            busy = out[1]
    return res


def summarize(res):
    per = []
    for p in range(4):
        a = BEGIN + p * 180 * DAY
        x = [v for t, v in res if a <= t < a + 180 * DAY]
        per.append((len(x), sum(x) / len(x) if x else 0.0))
    n = len(res)
    return per, n, (sum(v for _, v in res) / n if n else 0.0)


def passes(per, avg, random_avg):
    big = [e for n, e in per if n >= 30]
    return avg > 0 and len(big) >= 3 and all(e > 0 for e in big) and avg > random_avg


def main():
    with ThreadPoolExecutor(5) as ex:
        data = [d for d in ex.map(get, SYMS) if len(d) > 300]
    btc = get("BTCUSDT", "1d", DAY, BEGIN - 200 * DAY)
    if len(data) < 20 or len(btc) < 800:
        raise SystemExit(f"data kurang: {len(data)} koin, {len(btc)} hari BTC")
    up = uptrend_days(btc)
    series = [(d, ratios(d)) for d in data]
    share = []
    for p in range(4):
        a = BEGIN + p * 180 * DAY
        days = [up.get(a + i * DAY, False) for i in range(180)]
        share.append(f"P{p+1} {100*sum(days)/180:.0f}%")
    lines = [f"{'cara masuk':20}|" + "".join(f"  P{p+1} n  $/tr |" for p in range(4)) + " TOTAL n  $/tr"]
    passed = []
    for tp, sl in [(10, 5), (8, 8), (15, 7)]:
        random_avg = None
        for mode, mult in [("acak", 0), ("kejar", 1.5), ("kejar", 3), ("pullback", 1.5), ("pantul", 2.5)]:
            per, n, avg = summarize(simulate(series, up, mode, mult, tp, sl))
            name = f"{mode} {mult or ''} {tp}/{sl}"
            line = f"{name:20}|" + "".join(f"{pn:5} {e:+6.2f} |" for pn, e in per) + f"{n:6} {avg:+6.2f}"
            if mode == "acak":
                random_avg = avg
            elif passes(per, avg, random_avg):
                line += " LOLOS"
                passed.append(name)
            lines.append(line)
    text = "\n".join([f"{len(data)} koin, 4h, hanya saat BTC harian di atas EMA50.",
                      "Porsi hari yang tren naik: " + ", ".join(share),
                      f"LOLOS: {len(passed)} varian " + "; ".join(passed), ""] + lines)
    print(text)
    p = os.environ.get("GITHUB_STEP_SUMMARY")
    if p:
        open(p, "a").write("## Hasil backtest 3\n```\n" + text + "\n```\n")


if __name__ == "__main__":
    main()
