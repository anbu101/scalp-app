"""
test_report_engine.py — UI_ONE_LOOK_20261225 (TD-360, finding 27): the backtest report shows only what differs, in names people read,
and its figures are the ones it always computed. Pure module, made-up trades: no database, no market data, no HOME.

    python3 backend/app/backtest/report/test_report_engine.py
"""
import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))))
from app.backtest.report import report_engine as E                                # noqa: E402
from app.backtest.report.ai_narrative import insert_narrative                    # noqa: E402

fails, N = [], [0]
DAY = 1735702200                                                      # 1 Jan 2025, 09:00 IST


def check(tc, ok, msg, detail=""):
    N[0] += 1
    print(("  ✓ " if ok else "  ✗ ") + f"{tc}  {msg}" + ("" if ok else f"\n        -> {str(detail)[:700]}"), flush=True)
    if not ok:
        fails.append(tc)


def run(rid, sid, cfg, nets, year=0):
    return {"run_id": rid * 8, "strategy_id": sid, "date_from": "2025-01-01", "date_to": "2026-11-13", "config": cfg,
            "trades": [{"entry_ts": DAY + (year * 366 + i) * 86400, "exit_ts": DAY + (year * 366 + i) * 86400 + 9000, "exit_price": 1.0, "net_pnl": float(v), "pnl": float(v) + 50, "charges": 50.0} for i, v in enumerate(nets)]}


def section(md, head):
    a = md.index(f"## {head}")
    b = md.find("\n## ", a + 4)
    return md[a:b if b > 0 else None]


def cells(text):
    return [[c.strip() for c in line.strip().strip("|").split("|")] for line in text.splitlines() if line.startswith("|") and not set(line) <= set("|-")]


IC = {"entry_time": "09:18", "legs": [{"id": "L1", "action": "SELL", "opt_type": "CE", "sl_val": 42, "lots": 10}, {"id": "L2", "action": "SELL", "opt_type": "PE", "sl_val": 42, "lots": 10}],
      "adjust": {"L1": {"premium_max": 85}}, "adjust_on_sl": True, "min_entry_iv": 0, "slippage": 0.25}
VET = {"timeframe_minutes": 5, "sl_pct": 30.0, "tp_pct": 0, "leg_action": "SELL", "lots": 10, "entry_time": "09:20"}


def ic(sl, **more):
    c = dict(IC, **more)
    c["legs"] = [dict(IC["legs"][0], sl_val=sl), IC["legs"][1]]
    return c


# 1. three strategies, one run each: nothing was varied
md = (rep := E.generate_report([run("a", "IC_V4", IC, [900, -300]), run("b", "VET_V1", VET, [500]), run("c", "TMA_V2", {"mode": "SELL"}, [-200, 100])], "t", 0))["markdown"]
check("TC-UIBT-0014", "| Setting |" not in md and "No setting differs" in section(md, "1.") and "Nothing was varied" in section(md, "3.") and rep["summary"]["varied_axes"] == [],
      "one run of each strategy: a setting the others do not have is no difference, and no table per setting is written", md[:900])
check("TC-UIBT-0015", [r[0] for r in cells(section(md, "2."))[1:]] == ["IC4 aaaaaaaa", "VET bbbbbbbb", "TMA2 cccccccc"], "a run is called by its strategy and its number alone then",
      cells(section(md, "2.")))
check("TC-UIBT-0016", len(md) < 4000 and "Leg L1: SL value 42" in md and "legs" not in md and "sl_val" not in md and "more switched off or empty" in md,
      "all settings stand once at the end, in running text and in words", md[-1500:])

# 2. two runs of one strategy that differ in one setting of one leg
md = (rep := E.generate_report([run("a", "IC_V4", ic(42), [900, -300]), run("b", "IC_V4", ic(50), [1500])], "t", 0))["markdown"]
check("TC-UIBT-0017", cells(section(md, "1."))[1:] == [["Leg L1: SL value", "42", "50"]] and "1 setting differs" in section(md, "1."), "only the one setting of the one leg that differs, side by side", section(md, "1."))
rows = cells(section(md, "3."))
check("TC-UIBT-0018", rows[1:] == [["Leg L1: SL value", "42", "1", "₹600", "₹600", "₹300", "2.00"], ["", "50", "1", "₹1,500", "₹1,500", "₹0", "—"]],
      "one table for all settings, the name of a setting once", rows)
check("TC-UIBT-0019", rep["summary"]["runs"][0]["label"].endswith("aaaaaaaa [Leg L1: SL value 42]"), "the run's name carries what sets it apart", rep["summary"]["runs"][0]["label"])

# 3. older and newer runs: a setting that did not exist yet and the same setting switched off are the same
old, new = {"sl_pct": 30}, {"sl_pct": 30, "flip_guard": False, "min_premium": 0, "note": "", "rules": []}
s, v = E.config_axes([run("a", "VET_V1", old, [1]), run("b", "VET_V1", new, [1])])
check("TC-UIBT-0020", v == {} and s["sl_pct"] == 30, "a run saved before a setting existed equals a run with the setting off", (s, v))
s, v = E.config_axes([run("a", "VET_V1", old, [1]), run("b", "VET_V1", dict(new, min_premium=30), [1])])
check("TC-UIBT-0021", v == {"min_premium": [None, 30]}, "switched on in one of them, it is a difference", v)
md = E.generate_report([run("a", "VET_V1", old, [1]), run("b", "VET_V1", dict(new, min_premium=30), [1])], "t", 0)["markdown"]
check("TC-UIBT-0022", cells(section(md, "1."))[1:] == [["Min premium", "not set", "30"]], "and reads “not set” where a run has none", section(md, "1."))

# 4. a sweep over two settings beside another strategy
sweep = [run(x, "VET_V1", dict(VET, sl_pct=sl, tp_pct=tp), [net]) for x, sl, tp, net in (("a", 30, 60, 100), ("b", 40, 60, 300), ("c", 30, 90, 500), ("d", 40, 90, 700), ("e", 50, 60, 900), ("f", 50, 90, 1100))]
md = (rep := E.generate_report(sweep, "t", 0))["markdown"]
rows = cells(section(md, "3.").split("### Grid")[0])
check("TC-UIBT-0023", [r[:4] for r in rows[1:]] == [["SL %", "30", "2", "₹300"], ["", "40", "2", "₹500"], ["", "50", "2", "₹1,000"], ["TP %", "60", "3", "₹433"], ["", "90", "3", "₹767"]],
      "the setting with the most values leads; each value's mean goes over the other setting", rows)
check("TC-UIBT-0024", "### Grid — net P&L: SL % (rows) × TP % (cols)" in md and cells(md[md.index("### Grid"):])[1:4] == [["30", "₹100", "₹500"], ["40", "₹300", "₹700"], ["50", "₹900", "₹1,100"]], "two settings: the grid of all pairs", md[md.index("## 3."):][:900])
rep2 = E.generate_report(sweep + [run("g", "IC_V4", IC, [5000])], "t", 0)
rows = cells(section(rep2["markdown"], "3."))
check("TC-UIBT-0025", [r[:4] for r in rows[1:4]] == [["SL %", "30", "2", "₹300"], ["", "40", "2", "₹500"], ["", "50", "2", "₹1,000"]] and "### VET" in rep2["markdown"], "a run of another strategy changes none of these figures", rows)
check("TC-UIBT-0026", cells(section(rep2["markdown"], "1."))[1:] == [["SL %", "30, 40, 50"], ["TP %", "60, 90"]], "more than six runs: the values tried, not one column per run", section(rep2["markdown"], "1."))
check("TC-UIBT-0027", "Several settings changed at once" not in md and "Several settings changed at once" in E.generate_report([sweep[0], sweep[3]], "t", 0)["markdown"], "two runs that differ in two settings: the report says that it cannot tell which one did it")

# 5. what a report always had
two = [run("a", "VET_V1", VET, [1000, -400, 250]), run("b", "VET_V1", dict(VET, sl_pct=40), [200, 100])]
two[1]["trades"] += run("b", "VET_V1", VET, [-900], year=1)["trades"]
md = (rep := E.generate_report(two, "t", 0))["markdown"]
lead = cells(section(md, "2."))
check("TC-UIBT-0028", [r[1:] for r in lead[1:]] == [["₹850", "₹400", "2.12", "3.12", "₹283", "66.7%", "3"], ["-₹600", "₹900", "-0.67", "0.33", "-₹200", "66.7%", "3"]], "net, drawdown, factor, expectancy, hit rate and trades are computed as before", lead)
check("TC-UIBT-0029", cells(section(md, "4."))[1:] == [[lead[1][0], "₹850", "—"], [lead[2][0], "₹300", "-₹900"]] and "⚠ FLIP" in section(md, "5."), "the years and the flag of a run whose last year contradicts the others", section(md, "4."))
heads = re.findall(r"^## (.+)$", md, re.M)
check("TC-UIBT-0030", heads == ["1. What is compared", "2. Leaderboard", "3. Effect of each setting", "4. Year-by-Year (net P&L, entry-time IST)", "5. Robust Ranking (worst-year first)", "7. Observations", "Appendix — Settings that are the same", "Appendix — Definitions"],
      "the parts of the report; the AI text still finds its place", heads)
told = insert_narrative(md, "- One thing.", "model", "2026-11-17 13:05")
check("TC-UIBT-0031", "- One thing." in section(told, "7.") and "Not written yet" not in told and "## Appendix — Settings that are the same" in told, "the text of the local model replaces the note in its part, nothing else", told[-900:])
check("TC-UIBT-0032", [E._axis_label(k) for k in ("legs.L2.tp_val", "mtm_sl_per_lot", "noon_be_pct", "risk_reward_ratio", "s1.main.premium_max", "adj_buy_ce_max")] ==
      ["Leg L2: TP value", "MTM SL per lot", "Noon break-even %", "R:R", "S1 main: premium max", "Adj buy CE max"], "a setting's own name in words, also for a strategy the report does not know", [E._axis_label(k) for k in ("legs.L2.tp_val", "mtm_sl_per_lot")])
check("TC-UIBT-0033", E._fmt_axis_value("x", '["a|b", 2.0, true]') == "a/b, 2, on", "a value never breaks the table", E._fmt_axis_value("x", '["a|b", 2.0, true]'))

skip = E.generate_report([run("a", "BRK_V1", {"lots": 5}, [100]), run("b", "BRK_V1", {"lots": 5, "dte_lot_mult": {"1": 0}}, [300]), run("c", "VET_V1", {"dte_lot_mult": {}}, [1]), run("d", "VET_V1", {}, [1])], "t", 0)
check("TC-UIBT-0048", skip["summary"]["varied_axes"] == ["Days to expiry lot mult: 1"] and cells(section(skip["markdown"], "1."))[1:][0][1:3] == ["not set", "0"],
      "0 in a table by days to expiry (no trade that day) is a setting that differs from a missing day", (skip["summary"]["varied_axes"], section(skip["markdown"], "1.")))
warm = E.generate_report([run("a", "VET_V1", {"warmup_sessions": 10}, [100]), run("b", "VET_V1", {"warmup_sessions": 1}, [300])], "t", 0)
check("TC-UIBT-0049", warm["summary"]["varied_axes"] == ["Warmup sessions"], "the warm-up sessions count as a setting", warm["summary"]["varied_axes"])

# ── EMBER_F_20270101 ── (TD-438) Ember's runs of before Edition F have settings of their own
EMC_E, EMC_F = {"lots": 10, "ema_fast": 7, "ema_slow": 20, "sel_prem_min": 40}, {"edition": "F", "lots": 10, "quiet_in": 3.0, "stop_pct": 30.0, "pause_on": True}
rep = E.generate_report([run("a", "EMC_V1", EMC_E, [100]), run("b", "EMC_V1", EMC_F, [300]), run("c", "EMC_V1", dict(EMC_F, stop_pct=40.0), [500]), run("d", "VET_V1", VET, [1])], "t", 0)
md = rep["markdown"]
check("TC-EMF-0581", rep["summary"]["varied_axes"] == ["Stop %"] and cells(section(md, "1.")) == [["Setting", "EMC aaaaaaaa", "EMC F bbbbbbbb", "EMC F cccccccc", "VET dddddddd"], ["Stop %", "—", "30", "40", "—"]],
      "a run of Ember's older rules and one of its new ones are not held against each other; two of the new ones are, as for every strategy", section(md, "1."))
check("TC-EMF-0582", [r[:4] for r in cells(section(md, "3."))[1:]] == [["Stop %", "30", "1", "₹300"], ["", "40", "1", "₹500"]] and "### EMC F" in section(md, "3.")
      and "**EMC, 1 run:** EMA fast 7" in md and "**EMC F, 2 runs:** Edition F" in md and rep["summary"]["strategies"] == ["EMC_V1", "VET_V1"],
      "the effect of a setting is counted over the new runs alone, and the settings each of the two have in common stand apart at the end", (section(md, "3."), md[-1800:]))
md = E.generate_report([run("a", "EMC_V1", EMC_E, [100]), run("b", "EMC_V1", EMC_F, [300])], "t", 0)["markdown"]
check("TC-EMF-0581", "No setting differs" in section(md, "1.") and "Nothing was varied" in section(md, "3."), "one run of each: nothing is said to differ", section(md, "1."))

js = open(os.path.join(os.path.dirname(os.path.abspath(__file__)), *[".."] * 4, "frontend", "src", "pages", "backtest", "runDiff.js"), encoding="utf-8").read()
twin = [json.loads(re.search(rf"export const {n} = (.*?);\n", js, re.S)[1]) for n in ("NAMES", "WORDS", "NOT_A_SETTING")]
check("TC-UIBT-0042", twin == [E.AXIS_LABEL, E._WORDS, list(E._NOT_A_SETTING)], "the run list and the report call every setting by the same name", twin)

print(f"\n{N[0] - len(fails)} of {N[0]} checks passed" + (f"; FAILED: {sorted(set(fails))}" if fails else ""))
raise SystemExit(1 if fails else 0)
