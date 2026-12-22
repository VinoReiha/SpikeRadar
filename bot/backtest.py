#!/usr/bin/env python3
"""Backtest 2 SpikeRadar: menguji CARA MASUK berbeda. Hanya membaca data; tidak mengubah paper trading.

Periode: B1 + B2 = dua paruh dari 90 hari terakhir, LAMA = 90 hari sebelumnya.
LOLOS = rata-rata per trade positif di ketiganya, tiap periode minimal 50 trade.
"""
import json, os, time, urllib.request
from concurrent.futures import ThreadPoolExecutor

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
S = json.load(open(os.path.join(ROOT, "docs", "state.json")))
SYMS = [u["symbol"] for u in S["universe"]]
M, DAY = 900000, 86400000
END = S["scan_terakhir"] // (4 * 3600000) * (4 * 3600000)
B = END - 90 * DAY          # awal periode baru
MID = END - 45 * DAY
A = END - 180 * DAY         # awal periode lama
START = A - 10 * DAY
FEE = 0.001


def get(sym):
    out, cur = [], START
    while cur < END:
        url = (f"https://data-api.binance.vision/api/v3/klines?symbol={sym}&interval=15m"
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
        cur = rows[-1][0] + M
    return out


def resample(k, ms):
    out = []
    for t, o, h, l, c, v in k:
        b = t // ms * ms
        if out and out[-1][0] == b:
            x = out[-1]
            x[2], x[3], x[4], x[5] = max(x[2], h), min(x[3], l), c, x[5] + v
        else:
            out.append([b, o, h, l, c, v])
    return out


def ratios(k):
    r, s = [0] * len(k), 0.0
    for i, row in enumerate(k):
        if i >= 20:
            r[i] = row[5] / (s / 20) if s > 0 else 0
            s -= k[i - 20][5]
        s += row[5]
    return r


def exit_trade(k, start, entry, tp, sl, first_sl_only):
    """Kembalikan (pnl $ per posisi $100, indeks candle keluar). TP & SL satu candle = SL."""
    T, L = entry * (1 + tp / 100), entry * (1 - sl / 100)
    for j in range(start, len(k)):
        _, o, h, l, c, _ = k[j]
        if j > start and (o <= L or o >= T):
            x = o
        elif l <= L:
            x = L
        elif h >= T and not (first_sl_only and j == start):
            x = T
        else:
            continue
        gross = 100 / entry * x
        return gross - 100 - 100 * FEE - gross * FEE, j
    return None


def simulate(series, mode, mult, tp, sl):
    res = []
    for k, rat in series:
        busy = -1
        for i in range(20, len(k) - 1):
            t, o, h, l, c, v = k[i]
            if t < A or i <= busy:
                continue
            if mode == "acak":
                if i % 37:
                    continue
            elif rat[i] < mult:
                continue
            if mode in ("kejar", "pullback") and c <= o:
                continue
            if mode == "pantul" and not (c < o * 0.99):     # candle merah turun > 1%
                continue
            if mode == "pullback":
                limit, fill = (h + l) / 2, None
                for j in range(i + 1, min(i + 5, len(k))):   # order berlaku 4 candle
                    if k[j][3] < limit:
                        fill = j
                        break
                if fill is None:
                    busy = i + 4
                    continue
                entry = min(k[fill][1], limit)
                out = exit_trade(k, fill, entry, tp, sl, True)
            else:
                out = exit_trade(k, i + 1, k[i + 1][1], tp, sl, False)
            if out is None:
                break
            res.append((t, out[0]))
            busy = out[1]
    return res


def stat(res, a, b):
    x = [p for t, p in res if a <= t < b]
    if not x:
        return 0, 0.0, 0.0
    return len(x), 100 * sum(p > 0 for p in x) / len(x), sum(x) / len(x)


def main():
    with ThreadPoolExecutor(5) as ex:
        data = [d for d in ex.map(get, SYMS) if len(d) > 2000]
    if len(data) < 20:
        raise SystemExit(f"data kurang: hanya {len(data)} koin")
    plan = {
        "15m": (M, [(3, 1), (3, 2), (2, 2)]),
        "1h": (4 * M, [(6, 3), (4, 4), (8, 4)]),
        "4h": (16 * M, [(10, 5), (8, 8), (15, 7)]),
    }
    head = f"{'cara masuk':22}|{'B1 n  win% $/trade':^19}|{'B2 n  win% $/trade':^19}|{'LAMA n win% $/trade':^19}|"
    lines, passed = [], []
    for tf, (ms, exits) in plan.items():
        series = []
        for d in data:
            k = resample(d, ms)
            series.append((k, ratios(k)))
        lines += ["", f"=== timeframe {tf}", head]
        for mode, mults in [("acak", [0]), ("kejar", [1.5, 3]), ("pullback", [1.5, 3]), ("pantul", [2.5, 4])]:
            for mult in mults:
                for tp, sl in exits:
                    res = simulate(series, mode, mult, tp, sl)
                    s = [stat(res, B, MID), stat(res, MID, END), stat(res, A, B)]
                    ok = mode != "acak" and all(n >= 50 and e > 0 for n, _, e in s)
                    name = f"{mode} {mult or ''} tp{tp}/sl{sl}"
                    line = f"{name:22}|" + "".join(f"{n:6} {w:4.0f} {e:+6.2f} |" for n, w, e in s)
                    lines.append(line + (" LOLOS" if ok else ""))
                    if ok:
                        passed.append((min(e for _, _, e in s), f"{tf} {line}"))
    top = [f"{len(data)} koin. Fee 0.1% per sisi, $100 per posisi, tanpa batas harian.",
           f"LOLOS: {len(passed)} varian"] + [p[1] for p in sorted(passed, reverse=True)]
    text = "\n".join(top + lines)
    print(text)
    p = os.environ.get("GITHUB_STEP_SUMMARY")
    if p:
        open(p, "a").write("## Hasil backtest 2\n```\n" + text + "\n```\n")


if __name__ == "__main__":
    main()
