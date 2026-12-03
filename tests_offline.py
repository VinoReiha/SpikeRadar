"""Uji logika TP/SL, limit harian, dan sinyal dengan data buatan (tanpa internet)."""
import sys
sys.path.insert(0, "bot")
import radar  # noqa: E402

cfg = {"modal_awal": 5000, "ukuran_posisi": 100, "take_profit_pct": 5, "stop_loss_pct": 3,
       "maks_trade_per_hari": 3, "timeframe": "15m", "spike_pct": 50, "periode_rata_volume": 20,
       "wajib_candle_hijau": True, "fee_pct": 0.1, "jumlah_koin": 40, "zona_waktu_jam": 8, "kecualikan": []}
NOW = 1_800_000_000_000 // 900000 * 900000 + 60000   # 1 menit setelah candle 15m close
M15 = 900000

def k15(i, v, o=100, c=101):
    t = NOW - 60000 - (i + 1) * M15
    return [t, o, max(o, c) + .5, min(o, c) - .5, c, v, t + M15 - 1, v * c]

def series(spike_v, green=True):
    rows = [k15(i, 1000) for i in range(25, 0, -1)]
    rows.append(k15(0, spike_v, 100, 101 if green else 99))
    rows.append([NOW - 60000, 101, 101, 101, 101, 10, NOW - 60000 + M15 - 1, 0])  # candle berjalan
    return rows

data = {"A": series(1600), "B": series(1400), "C": series(2000, green=False),
        "D": series(3000), "E": series(2500), "F": series(1800)}

def fake(path, params=None):
    return data[params["symbol"]]

radar.binance = fake
st = radar.new_state(cfg)
st["universe"] = [{"koin": s, "symbol": s, "rank": i} for i, s in enumerate(data)]
_, market, sig = radar.scan(st, cfg, NOW)
names = sorted(s["symbol"] for s in sig)
assert names == ["A", "D", "E", "F"], names           # B cuma 1.4x, C candle merah
radar.open_positions(st, cfg, sig, NOW)
opened = [p["symbol"] for p in st["posisi"]]
assert opened == ["D", "E", "F"], opened              # 3 spike terbesar, A kena limit harian
assert any(s["status"].startswith("dilewati: batas") for s in st["sinyal"])
assert abs(st["kas"] - (5000 - 3 * 100.1)) < 1e-6
# scan ulang candle yang sama tidak menghasilkan sinyal lagi
_, _, sig2 = radar.scan(st, cfg, NOW)
assert sig2 == [], sig2

# --- TP/SL dengan candle 1m
def m1(t, o, h, l, c):
    return [t, o, h, l, c, 1, t + 59999]
later = NOW + 30 * 60000
entry = st["posisi"][0]["waktu_masuk"] // 60000 * 60000
path_tp = [m1(entry + 60000, 101, 102, 100.5, 101.5), m1(entry + 120000, 101.5, 106.2, 101, 106)]
path_sl = [m1(entry + 60000, 101, 101.2, 97.8, 98)]
path_both = [m1(entry + 60000, 101, 106.5, 97.5, 100)]
paths = {"D": path_tp, "E": path_sl, "F": path_both}
radar.binance = lambda path, params=None: paths[params["symbol"]] if params.get("interval") == "1m" else []
radar.manage_positions(st, cfg, later)
res = {t["symbol"]: (t["alasan"], round(t["pnl"], 2)) for t in st["riwayat"]}
print(res)
assert res["D"][0] == "TP" and abs(res["D"][1] - (5 - 0.1 - 0.105)) < 0.01
assert res["E"][0] == "SL" and abs(res["E"][1] - (-3 - 0.1 - 0.097)) < 0.01
assert res["F"][0] == "SL"                             # TP & SL satu menit -> konservatif SL
assert st["posisi"] == []
assert radar.trades_today(st, cfg, later) == 3          # trade tertutup tetap dihitung hari itu
print("SEMUA UJI LULUS. kas akhir:", round(st["kas"], 2))
