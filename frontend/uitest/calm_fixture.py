"""
calm_fixture.py — DASH_CALM_20261117: day scenes for the redesigned Dashboard, built on
dash_fixture (same rows: Live + Paper at 13:05) plus canned meter readings, the shape
/api/replay/meters returns (the real route is exercised in test_ui_calm.py on the
replay scene).
"""
import copy

from dash_fixture import FLEET


def _w(status, headline, side, score, word, items, reason=""):
    return {"ok": True, "watch": side == "entry", "live": {"active": True, "poll_ms": 2000, "stale": False, "no_feed": []},
            "waiting": {"status": status, "headline": headline, "items": items,
                        "meter": {"side": side, "score": score, "level": 3 if score >= 60 else 1, "word": word, "reason": reason}}}


METERS = {
    "IC_V2": _w("holding", "In trade since 09:18 — condor, adjustments on", "exit", 35, "calm",
                [{"ok": True, "text": "Short strikes outside the range", "value": "1.9% away"}]),
    "TMA_V2": _w("near", "In trade since 10:30 — E1 bearish SELL CE + hedge", "exit", 70, "imminent",
                 [{"ok": True, "text": "XOVER: EMA13 must stay below EMA55", "value": "-10.6"},
                  {"ok": True, "text": "SL 117.40 · S 23400CE (LTP 64.12)", "value": "53.28 away · 0% of the way"},
                  {"ok": None, "text": "TP 10.00 · S 23400CE", "value": "54.12 away · 15% of the way"}],
                 "0/1 flipped · edge 10.6 pts"),
    "TSG_V1": _w("holding", "Strangle held to 15:15 or the basket stop", "exit", 20, "calm",
                 [{"ok": True, "text": "Basket MTM above the stop", "value": "+3,920 vs −35,000"}]),
    "EMC_V1": _w("waiting", "Nearest to a buy: trend call, 2 of 4 conditions in place", "entry", 40, "building",   # ── EMBER_F_20270101 ── words of the new rules
                 [{"ok": False, "text": "Trend call · 5-minute average 7 over the 20", "value": "-4.2 pts"}], "Trend call: 2/4 in place, missing: 5-minute average 7 over the 20 (-4.2 pts)"),
    "BRK_V1": _w("waiting", "Needs a break of the opening range", "entry", 25, "far",
                 [{"ok": False, "text": "Close beyond the range", "value": "38 pts away"}], "range high 25,412 · 38 pts away"),
}


def paper_only():
    f = copy.deepcopy(FLEET)
    f["strategies"] = [r for r in f["strategies"] if r["book"] != "LIVE"]
    f["totals"]["LIVE"] = dict(f["totals"]["LIVE"], rows=0)
    f["paths"] = {"PAPER": f["paths"]["PAPER"]}
    f["active"] = len({r["id"] for r in f["strategies"]})
    return f


def pre_open():
    f = copy.deepcopy(FLEET)
    f["strategies"] = []
    for b in ("LIVE", "PAPER"):
        f["totals"][b] = dict(f["totals"][b], rows=0, gross=0, realised=0, unrealised=0)
    f["paths"] = {}
    f["active"] = 0
    f["idle"] = [{"id": "EMC_V1", "mode": "PAPER"}, {"id": "BRK_V1", "mode": "PAPER"}, {"id": "TMA_V2", "mode": "PAPER_LIVE"}]
    return f


# ── INDEX_PATH_20261117 ── today's index lines (09:15 → 13:05) in the /api/fleet/indices shape,
# and the live badge feed (/market_indices) with the same last price
def _walk(start, end, n, vol, seed):
    import random
    rnd = random.Random(seed)
    x, out = start, []
    for i in range(n):
        tgt = start + (end - start) * i / (n - 1)
        x += (tgt - x) * 0.2 + rnd.gauss(0, vol)
        out.append(round(x, 2))
    out[-1] = end
    return out


NOW_MIN_IDX = 785
_N = NOW_MIN_IDX - 555 + 1
NIFTY_PATH = [[555 + i, v] for i, v in enumerate(_walk(25310.0, 25492.70, _N, 3.0, 5))]
BANK_PATH = [[555 + i, v] for i, v in enumerate(_walk(61640.0, 61982.40, _N, 9.0, 6))]
SENSEX_PATH = [[555 + i, v] for i, v in enumerate(_walk(82790.0, 82417.35, _N, 11.0, 7))]   # ── SENSEX_TICKER_20261230 ── a falling day beside two rising ones
INDICES = {"ok": True, "day": "2026-11-17", "now_min": NOW_MIN_IDX, "indices": {
    "NIFTY": {"ltp": 25492.70, "prev_close": 25291.10, "path": NIFTY_PATH, "source": "kite+live", "note": None},
    "BANKNIFTY": {"ltp": 61982.40, "prev_close": 61575.85, "path": BANK_PATH, "source": "kite+live", "note": None},
    "SENSEX": {"ltp": 82417.35, "prev_close": 82671.90, "path": SENSEX_PATH, "source": "kite+live", "note": None}}}
MARKET = {"NIFTY": {"ltp": 25492.70, "prev_close": 25291.10, "change": 201.6, "change_pct": 0.8},
          "BANKNIFTY": {"ltp": 61982.40, "prev_close": 61575.85, "change": 406.55, "change_pct": 0.66},
          "SENSEX": {"ltp": 82417.35, "prev_close": 82671.90, "change": -254.55, "change_pct": -0.31}}
PRE_INDICES = {"ok": True, "day": "2026-11-17", "now_min": 533, "indices": {
    k: dict(v, path=[], source="none", ltp=v["prev_close"]) for k, v in INDICES["indices"].items()}}


# ── CARD_HEAD_20261117 / END_LABELS_20261117 ── 17 Nov mock-up scene: Tigris Live, Timberwolf Paper+Live,
# Icarus + Velvet Paper (the book lines end within ~₹3,000 of each other, Paper above Live)
def mix_scene():
    import dash_fixture as D
    R = D.row
    rows = [
        R("TSG_V1", "LIVE", "LIVE", "OPEN", 7480, 0, 7480, 0, 4, 0, stop=-35000, text="Strangle 24600 PE / 25700 CE + wings @ 09:16", seed=21, start=556),
        R("TMA_V2", "LIVE", "PAPER_LIVE", "OPEN", 6240, 0, 6240, 0, 2, 0, carried=True, text="Holding 25050 CE short + 26100 CE wing", seed=12),
        R("TMA_V2", "PAPER", "PAPER_LIVE", "OPEN", 6410, 0, 6410, 0, 2, 0, carried=True, text="Paper twin of the live spread", seed=13),
        R("IC_V2", "PAPER", "PAPER", "OPEN", 11860, 9240, 2620, 0, 4, 1, carried=True, text="Bought back 24950 PE ×195 @ 21.10 · +₹9,240", seed=24),
        R("VET_V1", "PAPER", "PAPER", "OPEN", -1340, 0, -1340, 0, 2, 0, carried=True, text="Holding 24700 PE short + 24300 PE wing (positional)", seed=25),
    ]

    def book_path(book):
        out = []
        for m in range(D.OPEN_MIN, D.NOW_MIN + 1):
            v = 0.0
            for r in rows:
                if r["book"] != book:
                    continue
                last = None
                for pt in r["path"]:
                    if pt[0] > m:
                        break
                    last = pt[1]
                v += last or 0.0
            out.append([m, round(v, 2)])
        return out
    paths = {"LIVE": book_path("LIVE"), "PAPER": book_path("PAPER")}

    def totals(book, week, month):
        g = round(sum(r["gross"] for r in rows if r["book"] == book), 2)
        c = round(sum(r["charges"] for r in rows if r["book"] == book), 2)
        pk = max(paths[book], key=lambda x: x[1])
        return {"rows": sum(1 for r in rows if r["book"] == book), "gross": g, "realised": round(sum(r["realised"] for r in rows if r["book"] == book), 2),
                "unrealised": round(sum(r["unrealised"] for r in rows if r["book"] == book), 2), "charges": c, "net": round(g - c, 2),
                "peak": pk[1], "peak_min": pk[0], "approx": False, "marks_stale": 0, "week_net": week, "week_trades": 9, "week_from": "2026-11-11",
                "month_net": month, "month_trades": 31, "month_from": "2026-11-01"}
    return {"ok": True, "server_ts": D.FLEET["server_ts"], "day": "2026-11-17", "session": D.FLEET["session"], "strategies": rows, "idle": [],
            "totals": {"LIVE": totals("LIVE", 28650, 1.12e5), "PAPER": totals("PAPER", 21480, 78900)}, "paths": paths, "fleet": 4, "active": 4}
