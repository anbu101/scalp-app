#!/usr/bin/env python3
"""FLEET_LEDGER_20261215 — the Fleet Monitor reads each machine's own trade ledger (TD-244).

Anbu 15 Dec: the Fleet Monitor's analytics should show the machines' absolute numbers, as their Analytics page.
App: backend/app/monitor/ledger.py (new) reads every closed LIVE leg exactly as /trades/history does
(_query_trades + _with_charges); the shipper sends new or changed rows with its normal POST (scan every 5 min,
300 a POST, the whole history after a start = the backfill) and marks them sent only on "ledger_acked".
Droplet: a ledger table (machine + trade id), the ingest stores rows and answers ledger_acked; the Day summary
analytics tabs read a machine's ledger when it has one, counted on the day each trade was ENTERED, as the app's
Analytics; machines on an older app keep the Daily Summary + snapshot legs, and the page names both.
Deploy the droplet first (an older droplet is simply sent the rows again at the next scan).
Tests: backend/app/monitor/test_monitor_ship.py (TC-MON-0035..0036), monitor_server/test_monitor_server.py
(TC-MONSRV-0139..0140).
Usage: python3 apply_fleet_ledger.py [--repo PATH] [--skip-tests] | --rollback
"""
import os
import shutil
import subprocess
import sys
import tempfile

FENCE = 'FLEET_LEDGER_20261215'
PARENT = 'FLEET_DAY_ANALYTICS_20261215'
PARENT_FILE = 'monitor_server/day_analytics.py'
TESTS = [
 [
  "backend",
  [
   "python3",
   "app/monitor/test_monitor_ship.py"
  ]
 ],
 [
  ".",
  [
   "python3",
   "monitor_server/test_monitor_server.py"
  ]
 ]
]          # (cwd, [cmd...]) run with a throw-away HOME
BUILD_COPIES = {"backend/": "desktop/src-tauri/backend/", "frontend/": "desktop/src-tauri/frontend/"}

SPANS = {}

EDITS = {
 "backend/app/monitor/shipper.py": [
  [
   "# those rows are marked sent, so a lost reply resends (the server de-dups).\n",
   "# those rows are marked sent, so a lost reply resends (the server de-dups).\n# ── FLEET_LEDGER_20261215 ── (TD-244) LEDGER. Every closed LIVE leg, read as the app's Analytics page reads it (monitor/ledger.py),\n# rides along: new or changed rows after a scan every 5 min, 300 per POST; the whole history after a start (the\n# droplet keeps rows by machine + trade id). Marked sent only when the droplet answers \"ledger_acked\".\n",
   1
  ],
  [
   "from app.monitor import outbox, snapshot, support   # ── SUPPORT_DOOR_20261214 ──\n",
   "from app.monitor import outbox, snapshot, support   # ── SUPPORT_DOOR_20261214 ──\nfrom app.monitor import ledger as ledger_mod   # ── FLEET_LEDGER_20261215 ──\n",
   1
  ],
  [
   "    def __init__(self, clock=time.time, poster=None, snap=None, ident=None, broker=None):\n",
   "    def __init__(self, clock=time.time, poster=None, snap=None, ident=None, broker=None, ledger=None):   # ── FLEET_LEDGER_20261215 ── ledger\n",
   1
  ],
  [
   "        self.support_fast_until = 0.0\n",
   "        self.support_fast_until = 0.0\n        self.ledger = ledger or ledger_mod.Ledger()   # ── FLEET_LEDGER_20261215 ── (TD-244) the trade ledger\n",
   1
  ],
  [
   "        if not events and not snap_due and not poll_due:\n",
   "        try:                                                   # ── FLEET_LEDGER_20261215 ── rows the droplet still needs\n            lrows = self.ledger.take(now)\n        except Exception:\n            lrows = []\n        if not events and not snap_due and not poll_due and not lrows:\n",
   1
  ],
  [
   "            body[\"support_results\"] = list(self.results[:20])\n",
   "            body[\"support_results\"] = list(self.results[:20])\n        if lrows:\n            body[\"ledger\"] = lrows                             # ── FLEET_LEDGER_20261215 ──\n",
   1
  ],
  [
   "            outbox.mark_sent(int(acked))\n",
   "            outbox.mark_sent(int(acked))\n        if lrows:                                              # ── FLEET_LEDGER_20261215 ── only what the droplet stored\n            n = data.get(\"ledger_acked\")\n            if isinstance(n, int) and not isinstance(n, bool) and n > 0:\n                self.ledger.acked(lrows[:n])\n            else:\n                self.ledger.refused(now)               # an older droplet: again at the next scan, not every tick\n",
   1
  ],
  [
   "        return 0.5 if len(events) >= BATCH else TICK_S\n",
   "        if lrows and self.ledger.pending:\n            return 2.0                       # ── FLEET_LEDGER_20261215 ── the rest of the backfill, inside the droplet's 60 / min\n        return 0.5 if len(events) >= BATCH else TICK_S\n",
   1
  ]
 ],
 "backend/app/monitor/test_monitor_ship.py": [
  [
   "#                                           ── KITE_STATUS_PORTAL_20261127 ── (TD-112) TC-MON-0029…0030\n",
   "#                                           ── KITE_STATUS_PORTAL_20261127 ── (TD-112) TC-MON-0029…0030\n#                                           ── FLEET_LEDGER_20261215 ── (TD-244) TC-MON-0035…0036\n",
   1
  ],
  [
   "\nshutil.rmtree(TMP, ignore_errors=True)\nprint(f\"\\n{'FAILED: ' + ', '.join(FAILS) if FAILS else 'ALL PASSED'}  ({34 - len(FAILS)}/34)\")\n",
   "\n\n# ── FLEET_LEDGER_20261215 ── (TD-244) the trade ledger: every closed LIVE leg, as Analytics reads it, sent to the Fleet Monitor\nfrom app.monitor import ledger  # noqa: E402\nhist = [{\"trade_id\": \"vet_trades:7\", \"strategy_id\": \"VET_V1\", \"tradingsymbol\": \"NIFTY25DEC24000CE\", \"state\": \"CLOSED\",\n         \"trade_direction\": \"SHORT\", \"qty\": 75, \"entry_price\": 100.0, \"exit_price\": 80.0, \"pnl_value\": 1500.0,\n         \"total_charges\": 61.234, \"net_pnl\": 1438.77, \"charges_est\": False, \"entry_time\": 1765000000,\n         \"exit_time\": 1765090000, \"exit_reason\": \"TP\", \"group_id\": \"G1\"},\n        {\"trade_id\": \"T9\", \"strategy_id\": \"IC_V4\", \"symbol\": \"X\", \"state\": \"CLOSED\", \"qty\": 65, \"entry_price\": 10,\n         \"exit_price\": 12, \"pnl_value\": 130.0, \"entry_time\": 1765000100, \"exit_time\": 1765000200},\n        {\"trade_id\": \"T10\", \"strategy_id\": \"IC_V4\", \"state\": \"OPEN\", \"entry_time\": 1765000300, \"pnl_value\": None},\n        {\"trade_id\": None, \"id\": 4, \"strategy_id\": \"BB_V1\", \"state\": \"CLOSED\", \"pnl_value\": -20.0, \"entry_time\": 1765000400}]\nr0 = ledger.row_of(hist[0])\nmapped = [ledger.row_of(h) for h in hist]\nreads = [0]\nbook = [list(m for m in mapped if m)]\n\n\ndef reader35():\n    reads[0] += 1\n    return [dict(r) for r in book[0]]\n\n\nL = ledger.Ledger(reader=reader35)\nt1 = L.take(1000.0)\nL.acked(t1)\nt2 = L.take(1010.0)                      # sent, scan not due: nothing, no read\nbook[0][1] = dict(book[0][1], exit_price=12.5, gross=162.5)\nt3 = L.take(1010.0 + ledger.SCAN_S)      # next scan: only the changed row\nL.refused(1400.0)\nt4 = L.take(1401.0)                      # refused: not again before the next scan\nimport inspect as _insp  # noqa: E402\nsrc35 = _insp.getsource(ledger.read_all)\ncheck(\"TC-MON-0035 the ledger is every closed LIVE leg as the app's Analytics page reads it (/trades/history: \"\n      \"_query_trades + _with_charges): gross, charges, net, times, reason, group; open rows skipped; a row without a \"\n      \"trade id gets one; after the droplet acks, only new or changed rows go, at the next 5-min scan; a refused batch \"\n      \"waits for the next scan (TD-244)\",\n      r0[\"trade_id\"] == \"vet_trades:7\" and r0[\"gross\"] == 1500.0 and r0[\"charges\"] == 61.23 and r0[\"net\"] == 1438.77\n      and r0[\"direction\"] == \"SHORT\" and r0[\"entry_ts\"] == 1765000000 and r0[\"exit_ts\"] == 1765090000\n      and r0[\"reason\"] == \"TP\" and r0[\"group_id\"] == \"G1\" and r0[\"symbol\"] == \"NIFTY25DEC24000CE\"\n      and mapped[1][\"net\"] == 130.0 and mapped[1][\"charges\"] is None and mapped[2] is None\n      and mapped[3][\"trade_id\"] == \"BB_V1:4:1765000400\"\n      and len(t1) == 3 and t2 == [] and [r[\"trade_id\"] for r in t3] == [\"T9\"] and t4 == [] and reads[0] == 2\n      and \"_query_trades\" in src35 and \"_with_charges\" in src35,\n      (r0, mapped, t1, t2, t3, t4, reads))\n\nbig = [{\"trade_id\": f\"L{i}\", \"strategy_id\": \"TMA_V2\", \"net\": float(i)} for i in range(350)]\nposts36 = []\nmode36 = [\"ack\"]\n\n\ndef poster36(body):\n    posts36.append(body)\n    n = len(body.get(\"ledger\") or [])\n    return R(200, {\"ok\": True, \"acked\": None, \"enabled\": True, **({\"ledger_acked\": n} if mode36[0] == \"ack\" else {})})\n\n\nclk36 = [datetime(2026, 12, 13, 20, 0, tzinfo=timezone(timedelta(hours=5, minutes=30))).timestamp()]\nsh36 = shipper.Shipper(clock=lambda: clk36[0], poster=poster36, ident=lambda: dict(ident), broker=lambda now: None,\n                       snap=lambda: {\"market_open\": False, \"totals\": {}}, ledger=ledger.Ledger(reader=lambda: big))\nw1 = sh36.step()\nn1 = len(posts36[-1].get(\"ledger\") or [])\nclk36[0] += w1\nw2 = sh36.step()\nn2 = len(posts36[-1].get(\"ledger\") or [])\nnp36 = len(posts36)\nclk36[0] += 5\nsh36.step()                                     # all acked, no scan due: no ledger in any POST\nquiet36 = all(\"ledger\" not in b for b in posts36[np36:])\nold = shipper.Shipper(clock=lambda: clk36[0], poster=poster36, ident=lambda: dict(ident), broker=lambda now: None,\n                      snap=lambda: {\"market_open\": False, \"totals\": {}}, ledger=ledger.Ledger(reader=lambda: big[:5]))\nmode36[0] = \"old\"\nold.step()\nk = len(posts36)\nfor _ in range(3):\n    clk36[0] += 5\n    old.step()\nagain = sum(1 for b in posts36[k:] if b.get(\"ledger\"))\ncheck(\"TC-MON-0036 the shipper sends the ledger with its normal POST: 300 rows, the rest 2 s later (inside the \"\n      \"droplet's 60 a minute), nothing more once all are acked; a droplet that does not answer ledger_acked (older \"\n      \"server) is not sent the rows again every tick (TD-244)\",\n      n1 == 300 and w1 == 2.0 and n2 == 50 and w2 != 2.0 and quiet36 and again == 0\n      and shipper.Shipper().ledger.reader is None,\n      (n1, w1, n2, w2, quiet36, again))\n\nshutil.rmtree(TMP, ignore_errors=True)\nprint(f\"\\n{'FAILED: ' + ', '.join(FAILS) if FAILS else 'ALL PASSED'}  ({36 - len(FAILS)}/36)\")   # ── FLEET_LEDGER_20261215 ──\n",
   1
  ]
 ],
 "monitor_server/store.py": [
  [
   "CREATE TABLE IF NOT EXISTS audit (\n  id INTEGER PRIMARY KEY AUTOINCREMENT, ts REAL NOT NULL, username TEXT, action TEXT NOT NULL,\n  detail TEXT, ip TEXT);\n\"\"\"\n",
   "CREATE TABLE IF NOT EXISTS audit (\n  id INTEGER PRIMARY KEY AUTOINCREMENT, ts REAL NOT NULL, username TEXT, action TEXT NOT NULL,\n  detail TEXT, ip TEXT);\n-- ── FLEET_LEDGER_20261215 ── (TD-244) each machine's trade ledger: every closed LIVE leg, as its Analytics page reads it\nCREATE TABLE IF NOT EXISTS ledger (\n  device_key TEXT NOT NULL, trade_id TEXT NOT NULL, strategy_id TEXT, entry_ts INTEGER, exit_ts INTEGER,\n  entry_day TEXT, exit_day TEXT, data TEXT NOT NULL, updated_at REAL NOT NULL, PRIMARY KEY (device_key, trade_id));\nCREATE INDEX IF NOT EXISTS ledger_entry_day ON ledger (entry_day);\n\"\"\"\n",
   1
  ],
  [
   "def event_counts(day: str, day_to: Optional[str] = None) -> Dict[str, Dict[str, int]]:\n",
   "# ── FLEET_LEDGER_20261215 ── (TD-244) the machines' trade ledgers\nMAX_LEDGER = 1000\nLEDGER_NUM = (\"qty\", \"entry_price\", \"exit_price\", \"gross\", \"charges\", \"net\")\nLEDGER_STR = ((\"trade_id\", 120), (\"strategy_id\", 40), (\"symbol\", 60), (\"direction\", 5), (\"reason\", 60), (\"group_id\", 80))\n\n\ndef store_ledger(device_key: str, rows: Any, now: float) -> int:\n    \"\"\"Keeps each row by machine + trade id (a resend replaces it). Returns how many rows were read, kept or\n    not (a malformed one is skipped, never asked for again): the machine marks that many sent.\"\"\"\n    if not isinstance(rows, list):\n        return 0\n    rows = rows[:MAX_LEDGER]\n    with conn() as c:\n        for r in rows:\n            if not isinstance(r, dict) or not str(r.get(\"trade_id\") or \"\").strip():\n                continue\n            x: Dict[str, Any] = {k: (str(r[k])[:n] if r.get(k) is not None else None) for k, n in LEDGER_STR}\n            for k in LEDGER_NUM:\n                try:\n                    x[k] = round(float(r[k]), 2) if r.get(k) is not None else None\n                except Exception:\n                    x[k] = None\n            ets, xts = None, None\n            try:\n                ets = int(float(r.get(\"entry_ts\") or 0)) or None\n                xts = int(float(r.get(\"exit_ts\") or 0)) or None\n            except Exception:\n                pass\n            x.update(entry_ts=ets, exit_ts=xts, charges_est=bool(r.get(\"charges_est\")))\n            c.execute(\"INSERT OR REPLACE INTO ledger (device_key, trade_id, strategy_id, entry_ts, exit_ts, entry_day,\"\n                      \" exit_day, data, updated_at) VALUES (?,?,?,?,?,?,?,?,?)\",\n                      (device_key, x[\"trade_id\"], x[\"strategy_id\"] or \"\", ets, xts, ist_day(ets or xts),\n                       ist_day(xts or ets), json.dumps(x, separators=(\",\", \":\")), now))\n    return len(rows)\n\n\ndef ledger_between(day_from: str, day_to: str, device_keys: Any = ()) -> List[Dict[str, Any]]:\n    \"\"\"In-fleet machines' ledger rows ENTERED from day_from to day_to (both included), as the app's Analytics\n    counts them; device_keys = only those machines (empty = all).\"\"\"\n    sql = f\"SELECT * FROM ledger WHERE entry_day>=? AND entry_day<=? AND {IN_FLEET}\"\n    args: list = [day_from, day_to]\n    keys = [str(k) for k in (device_keys or []) if k][:50]\n    if keys:\n        sql += f\" AND device_key IN ({','.join('?' * len(keys))})\"\n        args.extend(keys)\n    out = []\n    for r in _rows(sql + \" ORDER BY entry_ts, trade_id\", tuple(args)):\n        try:\n            r[\"data\"] = json.loads(r[\"data\"])\n        except Exception:\n            r[\"data\"] = {}\n        out.append(r)\n    return out\n\n\ndef ledger_devices() -> set:\n    \"\"\"Machines that have sent their ledger (any row, any day).\"\"\"\n    return {r[\"device_key\"] for r in _rows(\"SELECT DISTINCT device_key FROM ledger\")}\n\n\ndef event_counts(day: str, day_to: Optional[str] = None) -> Dict[str, Dict[str, int]]:\n",
   1
  ]
 ],
 "monitor_server/server.py": [
  [
   "import watcher   # ── FLEET_WATCH_20261127 ──\n",
   "import watcher   # ── FLEET_WATCH_20261127 ──\nimport day_analytics   # ── FLEET_LEDGER_20261215 ──\n",
   1
  ],
  [
   "    if isinstance(body.get(\"snapshot\"), dict):\n        store.store_snapshot(lic[\"key\"], body[\"snapshot\"], now)\n",
   "    if isinstance(body.get(\"snapshot\"), dict):\n        store.store_snapshot(lic[\"key\"], body[\"snapshot\"], now)\n    led = store.store_ledger(lic[\"key\"], body[\"ledger\"], now) if isinstance(body.get(\"ledger\"), list) else None   # ── FLEET_LEDGER_20261215 ──\n",
   1
  ],
  [
   "    out = {\"ok\": True, \"acked\": res[\"acked\"], \"enabled\": bool(dev.get(\"enabled\", 1))}\n",
   "    out = {\"ok\": True, \"acked\": res[\"acked\"], \"enabled\": bool(dev.get(\"enabled\", 1))}\n    if led is not None:\n        out[\"ledger_acked\"] = led   # ── FLEET_LEDGER_20261215 ── the machine marks that many rows sent\n",
   1
  ],
  [
   "        legs = store.legs(d_from, d_to, pick, None, limit=50000) if view not in (\"\", \"summary\") else None\n        return pages.day_range_page(u, devs, only(store.day_summaries_between(d_from, d_to)),\n                                    only_c(store.event_counts(d_from, d_to)), d_from, d_to, badge=_badge(),\n                                    partial=_partial(request), live=d_to == today, picked=pick, legs=legs, view=view)\n",
   "        legs = store.legs(d_from, d_to, pick, None, limit=50000) if view not in (\"\", \"summary\") else None\n        sums = only(store.day_summaries_between(d_from, d_to))\n        an = None   # ── FLEET_LEDGER_20261215 ── (TD-244) a machine that sends its ledger: the analytics read it, as its Analytics page\n        if legs is not None:\n            cov = store.ledger_devices()\n            a_s, a_l = day_analytics.merge(sums, legs, store.ledger_between(d_from, d_to, pick), cov)\n            an = (a_s, a_l, cov)\n        return pages.day_range_page(u, devs, sums,\n                                    only_c(store.event_counts(d_from, d_to)), d_from, d_to, badge=_badge(),\n                                    partial=_partial(request), live=d_to == today, picked=pick, legs=legs, view=view,\n                                    an=an)\n",
   1
  ]
 ],
 "monitor_server/pages.py": [
  [
   "                   live: bool = False, picked=(), legs=None,\n                   view: str = \"summary\") -> str:   # ── FLEET_DAY_MACHINES_20261215 ── ── FLEET_DAY_ANALYTICS_20261215 ── legs, view\n",
   "                   live: bool = False, picked=(), legs=None,\n                   view: str = \"summary\", an=None) -> str:   # ── FLEET_DAY_MACHINES_20261215 ── ── FLEET_DAY_ANALYTICS_20261215 ── legs, view\n    # ── FLEET_LEDGER_20261215 ── an = (sums, legs, machines with a ledger) for the analytics tabs\n",
   1
  ],
  [
   "        return layout(\"Day summary\", top + day_analytics.render(view, sums, legs or [], d_from, d_to), user, \"/day\",\n                      live=live, badge=badge, partial=partial)\n",
   "        a_s, a_l, cov = an if an else (sums, legs or [], set())   # ── FLEET_LEDGER_20261215 ──\n        keys = list(picked) or [d[\"key\"] for d in devs]\n        return layout(\"Day summary\", top + day_analytics.render(\n            view, a_s, a_l, d_from, d_to, ledger_names=[labels.get(k, k) for k in keys if k in cov],\n            other_names=[labels.get(k, k) for k in keys if k not in cov]), user, \"/day\",\n            live=live, badge=badge, partial=partial)\n",
   1
  ]
 ],
 "monitor_server/day_analytics.py": [
  [
   "Pure functions; pages.py draws the page around them.",
   "── FLEET_LEDGER_20261215 ── (TD-244) A machine that sends its trade ledger (every closed LIVE leg, as its Analytics page reads\nit) is read from the ledger instead, counted on the day each trade was ENTERED, as on the app: merge().\nPure functions; pages.py draws the page around them.",
   1
  ],
  [
   "from store import IST\n",
   "from store import IST, ist_day\nfrom strategies import codename   # ── FLEET_LEDGER_20261215 ──\n",
   1
  ],
  [
   "        ets, xts = int(_f(x.get(\"entry_ts\"))), int(_f(x.get(\"exit_ts\")))\n        t = by.setdefault((r[\"device_key\"], r.get(\"strategy_id\") or \"\", ets),\n                          {\"device\": r[\"device_key\"], \"strategy\": r.get(\"strategy_id\") or \"\", \"entry_ts\": ets,\n                           \"exit_ts\": xts, \"net\": 0.0, \"legs\": 0, \"reason\": \"\"})\n",
   "        ets, xts = int(_f(x.get(\"entry_ts\"))), int(_f(x.get(\"exit_ts\")))\n        t = by.setdefault((r[\"device_key\"], r.get(\"strategy_id\") or \"\", x.get(\"group\") or ets),   # ── FLEET_LEDGER_20261215 ── a ledger group\n                          {\"device\": r[\"device_key\"], \"strategy\": r.get(\"strategy_id\") or \"\", \"entry_ts\": ets,\n                           \"exit_ts\": xts, \"net\": 0.0, \"legs\": 0, \"reason\": \"\"})\n        if ets and (not t[\"entry_ts\"] or ets < t[\"entry_ts\"]):\n            t[\"entry_ts\"] = ets\n",
   1
  ],
  [
   "def closed_legs(legs: Iterable[Dict[str, Any]], d_from: str, d_to: str) -> List[Dict[str, Any]]:\n",
   "def from_ledger(rows: Iterable[Dict[str, Any]]) -> tuple:\n    \"\"\"── FLEET_LEDGER_20261215 ── ledger rows → (day sums, legs) in the shapes above, each on the day the trade was ENTERED:\n    booked = gross, charges as the machine has them (booked, else the Zerodha model), one closed per leg.\"\"\"\n    by: Dict[tuple, Dict[str, Any]] = {}\n    legs = []\n    for r in rows:\n        x = r.get(\"data\") or {}\n        dev, sid = r[\"device_key\"], str(r.get(\"strategy_id\") or \"\")\n        day = r.get(\"entry_day\") or ist_day(x.get(\"entry_ts\")) or \"\"\n        s = by.setdefault((dev, day), {\"device_key\": dev, \"day\": day,\n                                       \"totals\": {\"realised\": 0.0, \"charges\": 0.0, \"closed_trades\": 0}, \"st\": {}})\n        gross, ch = _f(x.get(\"gross\")), _f(x.get(\"charges\"))\n        s[\"totals\"][\"realised\"] += gross\n        s[\"totals\"][\"charges\"] += ch\n        s[\"totals\"][\"closed_trades\"] += 1\n        row = s[\"st\"].setdefault(sid, {\"id\": sid, \"codename\": codename(sid) or sid, \"closed_trades\": 0, \"realised\": 0.0})\n        row[\"closed_trades\"] += 1\n        row[\"realised\"] += gross\n        legs.append({\"device_key\": dev, \"strategy_id\": sid, \"day\": day, \"is_open\": 0,\n                     \"data\": {\"entry_ts\": x.get(\"entry_ts\"), \"exit_ts\": x.get(\"exit_ts\"), \"net\": gross - ch,\n                              \"reason\": x.get(\"reason\"), \"group\": x.get(\"group_id\")}})\n    sums = [{\"device_key\": s[\"device_key\"], \"day\": s[\"day\"], \"totals\": s[\"totals\"], \"rows\": list(s[\"st\"].values())}\n            for s in sorted(by.values(), key=lambda s: (s[\"day\"], s[\"device_key\"]))]\n    return sums, legs\n\n\ndef merge(sums: List[Dict[str, Any]], legs: List[Dict[str, Any]], ledger_rows: Iterable[Dict[str, Any]],\n          covered: Iterable[str]) -> tuple:\n    \"\"\"── FLEET_LEDGER_20261215 ── machines in `covered` (they send their ledger) come from the ledger; the others keep their Daily\n    Summary and snapshot legs.\"\"\"\n    cov = set(covered)\n    ls, ll = from_ledger(r for r in ledger_rows if r[\"device_key\"] in cov)\n    return ([s for s in sums if s[\"device_key\"] not in cov] + ls, [g for g in legs if g[\"device_key\"] not in cov] + ll)\n\n\ndef closed_legs(legs: Iterable[Dict[str, Any]], d_from: str, d_to: str) -> List[Dict[str, Any]]:\n",
   1
  ],
  [
   "def render(view: str, sums: List[Dict[str, Any]], legs: List[Dict[str, Any]], d_from: str, d_to: str) -> str:\n    from pages import e, money\n",
   "def render(view: str, sums: List[Dict[str, Any]], legs: List[Dict[str, Any]], d_from: str, d_to: str,\n           ledger_names: Iterable[str] = (), other_names: Iterable[str] = ()) -> str:   # ── FLEET_LEDGER_20261215 ──\n    from pages import e\n    ledger_names, other_names = list(ledger_names), list(other_names)\n    if not ledger_names:\n        return _render(view, sums, legs, d_from, d_to, None)\n    note = ('<p class=\"foot\">Read from each machine\\'s own trade database, as its Analytics page reads it: every '\n            'closed LIVE leg, counted on the day it was <b>entered</b>; net = gross − charges (booked, else the Zerodha '\n            f'model). Legs of one group are one trade. Machines: {e(\", \".join(ledger_names))}.'\n            + (f' {e(\", \".join(other_names))}: no ledger yet (older app), so its Daily Summary and trade legs, '\n               'counted on the day trades closed.' if other_names else \"\") + '</p>')\n    out = _render(view, sums, legs, d_from, d_to, note)\n    return out if view in (\"kpis\", \"equity\") or \"class=\\\"empty\\\"\" in out else out + note\n\n\ndef _render(view: str, sums: List[Dict[str, Any]], legs: List[Dict[str, Any]], d_from: str, d_to: str,\n            src: Optional[str]) -> str:\n    from pages import e, money\n",
   1
  ],
  [
   "            'legs of one strategy entered in the same second are one trade. Open legs are not counted.</p>')\n",
   "            'legs of one strategy entered in the same second are one trade. Open legs are not counted.</p>')\n    note = src or note   # ── FLEET_LEDGER_20261215 ──\n",
   1
  ]
 ],
 "monitor_server/test_monitor_server.py": [
  [
   "#                                        ── FLEET_DAY_ANALYTICS_20261215 ── (TD-242, DEF-181) TC-MONSRV-0137…0138, 0134/0136 reworded\n",
   "#                                        ── FLEET_DAY_ANALYTICS_20261215 ── (TD-242, DEF-181) TC-MONSRV-0137…0138, 0134/0136 reworded\n#                                        ── FLEET_LEDGER_20261215 ── (TD-244) TC-MONSRV-0139…0140\n",
   1
  ],
  [
   "\n\nuv.should_exit = True\nprint(f\"\\n{'FAILED: ' + ', '.join(FAILS) if FAILS else 'ALL PASSED'}  ({OK[0]}/{OK[0] + len(FAILS)})\")\n",
   "\n\n# ── FLEET_LEDGER_20261215 ── (TD-244) each machine's trade ledger: stored by trade id, read by the analytics as the app's Analytics\nwith sqlite3.connect(TMP / \"licenses.db\") as c:\n    c.execute(\"INSERT OR REPLACE INTO licenses VALUES ('KEY-LEDG', 'Ledger Mac', 'STANDARD', 'HW-LEDG', 0)\")\nLR = [{\"trade_id\": \"vet_trades:1\", \"strategy_id\": \"VET_V1\", \"entry_ts\": _ist(\"2026-10-05 10:00\"),\n       \"exit_ts\": _ist(\"2026-10-05 11:00\"), \"gross\": 400, \"charges\": 20, \"net\": 380, \"reason\": \"TP\", \"group_id\": \"G1\"},\n      {\"trade_id\": \"vet_trades:2\", \"strategy_id\": \"VET_V1\", \"entry_ts\": _ist(\"2026-10-05 10:00\"),\n       \"exit_ts\": _ist(\"2026-10-05 11:00\"), \"gross\": -100, \"charges\": 10, \"net\": -110, \"reason\": \"TP\", \"group_id\": \"G1\"},\n      {\"trade_id\": \"ic4:9\", \"strategy_id\": \"IC_V4\", \"entry_ts\": _ist(\"2026-10-04 15:00\"),\n       \"exit_ts\": _ist(\"2026-10-05 10:00\"), \"gross\": 1000, \"charges\": 50, \"net\": 950, \"reason\": \"SC\"},\n      {\"trade_id\": \"tma2_trades:3\", \"strategy_id\": \"TMA_V2\", \"entry_ts\": _ist(\"2026-10-08 14:00\"),\n       \"exit_ts\": _ist(\"2026-10-12 09:20\"), \"gross\": -400, \"charges\": 30, \"net\": -430, \"reason\": \"SL\"},\n      {\"strategy_id\": \"BAD\"}, \"junk\"]\nstore.NEW_MACHINES = \"approval\"\nr139a = ingest2(\"KEY-LEDG\", \"HW-LEDG\", ledger=LR)                 # a new machine waits for approval: nothing kept\nstore.NEW_MACHINES = \"auto\"\nn139a = len(store.ledger_between(\"2026-10-01\", \"2026-10-31\", [\"KEY-LEDG\"]))\nwith store.conn() as c:\n    c.execute(\"UPDATE devices SET membership='in' WHERE key='KEY-LEDG'\")\n    c.execute(\"INSERT OR REPLACE INTO day_summary (device_key, day, ts, totals, rows) VALUES ('KEY-LEDG', '2026-10-06', ?,\"\n              \" ?, '[]')\", (time.time(), _json.dumps({\"realised\": 99999, \"charges\": 1, \"closed_trades\": 5})))\nr139b = ingest2(\"KEY-LEDG\", \"HW-LEDG\", ledger=LR)\nLR[3] = dict(LR[3], gross=-500, net=-530)\nr139c = ingest2(\"KEY-LEDG\", \"HW-LEDG\", ledger=[LR[3]])            # changed on the machine: replaced, not doubled\nr139d = ingest2(\"KEY-LEDG\", \"HW-LEDG\")                            # no ledger: no ledger_acked\ngot = store.ledger_between(\"2026-10-05\", \"2026-10-08\", [\"KEY-LEDG\"])\ncheck(\"TC-MONSRV-0139 the ingest keeps each machine's trade ledger by trade id: a resend replaces the row, a malformed \"\n      \"row is skipped but counted (ledger_acked = rows read, so the machine stops sending it), a machine not in the \"\n      \"fleet keeps nothing and gets no ledger_acked; rows are found by the day they were entered (TD-244)\",\n      r139a.status_code == 200 and \"ledger_acked\" not in r139a.json() and n139a == 0\n      and r139b.json().get(\"ledger_acked\") == 6 and r139c.json().get(\"ledger_acked\") == 1\n      and \"ledger_acked\" not in r139d.json()\n      and sorted(g[\"trade_id\"] for g in got) == [\"tma2_trades:3\", \"vet_trades:1\", \"vet_trades:2\"]\n      and [g[\"data\"][\"net\"] for g in got if g[\"trade_id\"] == \"tma2_trades:3\"] == [-530.0]\n      and len(store.ledger_between(\"2026-10-01\", \"2026-10-31\", [\"KEY-LEDG\"])) == 4\n      and \"KEY-LEDG\" in store.ledger_devices() and \"RGA\" not in store.ledger_devices(),\n      (r139a.json(), r139b.json(), r139c.json(), r139d.json(), got))\n\nP140 = \"/day?from=2026-10-05&to=2026-10-08&device=KEY-LEDG&view=\"\nk140 = admin.get(P140 + \"kpis\").text\ns140 = admin.get(P140 + \"strategies\").text\nx140 = admin.get(P140 + \"exits\").text\nmix = admin.get(\"/day?from=2026-10-05&to=2026-10-08&device=KEY-LEDG&device=RGA&view=kpis\").text\nsum140 = admin.get(\"/day?from=2026-10-05&to=2026-10-08&device=KEY-LEDG\").text\nrga140 = admin.get(\"/day?from=2026-10-05&to=2026-10-08&device=RGA&view=kpis\").text\ncheck(\"TC-MONSRV-0140 the analytics tabs read a machine's trade ledger when it sends one, as the app's Analytics: \"\n      \"trades counted on the day they were entered (one entered the day before the period is out, one closed after \"\n      \"it is in), net = gross − charges, a group's legs are one trade, its Daily Summary is not used there; the note \"\n      \"names the machines on the ledger and those on an older app; the Summary tab and a machine with no ledger are \"\n      \"as before (TD-244)\",\n      \"−₹260\" in k140 and \"−₹200\" in k140 and \"own trade database\" in k140 and \"Ledger Mac\" in k140\n      and \"99,999\" not in k140 and \">2<\" in k140.split(\"BY TRADE\")[1][:400]\n      and \"<b>Velvet</b>\" in s140 and \"<b>Timberwolf</b>\" in s140 and \"Icefield\" not in s140\n      and \"own trade database\" in s140 and \"<b>SL</b>\" in x140 and \"<b>SC</b>\" not in x140\n      and \"Range A: no ledger yet\" in mix and \"+₹470\" in mix\n      and \"99,999\" in sum140 and \"own trade database\" not in sum140\n      and \"+₹730\" in rga140 and \"own trade database\" not in rga140,\n      (k140[-1500:], mix[-800:]))\n\n\nuv.should_exit = True\nprint(f\"\\n{'FAILED: ' + ', '.join(FAILS) if FAILS else 'ALL PASSED'}  ({OK[0]}/{OK[0] + len(FAILS)})\")\n",
   1
  ]
 ]
}

NEW_FILES = {
 "backend/app/monitor/ledger.py": "# backend/app/monitor/ledger.py — ── FLEET_LEDGER_20261215 ── (TD-244)\n#\n# The machine's own trade ledger for the Fleet Monitor: every CLOSED LIVE leg, read exactly as the app's\n# Analytics page reads it (api/trade_history_routes: _query_trades + _with_charges, the /trades/history\n# feed), so the portal's analytics can show the same absolute numbers as the machine, on every machine.\n# The snapshot's legs cover only today; this covers the whole history.\n#\n# CADENCE. A full read every SCAN_S (a few hundred rows: cheap). Rows the droplet has not acknowledged in\n# their current form (new, or changed since: a late fill price, booked charges) go out, BATCH per POST,\n# riding on the shipper's normal POST. The first read after a start sends everything (the droplet keeps\n# rows by machine + trade id, so a resend is harmless): that is also the backfill of older trades.\n# A droplet that does not answer \"ledger_acked\" (older server) gets the rows again only at the next scan.\n#\n# Read-only on the app's database; never raises (a failed read sends nothing).\nfrom __future__ import annotations\n\nimport hashlib\nimport json\nfrom typing import Any, Callable, Dict, List, Optional\n\nSCAN_S = 300\nBATCH = 300\n\n\ndef _num(v: Any) -> Optional[float]:\n    try:\n        return None if v is None else round(float(v), 2)\n    except Exception:\n        return None\n\n\ndef _int(v: Any) -> Optional[int]:\n    try:\n        return int(float(v)) if v not in (None, \"\") else None\n    except Exception:\n        return None\n\n\ndef row_of(d: Dict[str, Any]) -> Optional[Dict[str, Any]]:\n    \"\"\"One /trades/history row → the ledger row the droplet stores; None for an open or unpriced row.\"\"\"\n    if d.get(\"state\") != \"CLOSED\" or d.get(\"pnl_value\") is None:\n        return None\n    tid = d.get(\"trade_id\") or (f'{d.get(\"strategy_id\")}:{d.get(\"id\")}:{d.get(\"entry_time\")}' if d.get(\"entry_time\") else None)\n    if not tid:\n        return None\n    gross = _num(d.get(\"pnl_value\"))\n    ch = _num(d.get(\"total_charges\"))\n    net = _num(d.get(\"net_pnl\"))\n    return {\"trade_id\": str(tid)[:120], \"strategy_id\": str(d.get(\"strategy_id\") or \"\")[:40],\n            \"symbol\": str(d.get(\"tradingsymbol\") or d.get(\"symbol\") or \"\")[:60],\n            \"direction\": str(d.get(\"trade_direction\") or \"LONG\").upper()[:5], \"qty\": _int(d.get(\"qty\")),\n            \"entry_price\": _num(d.get(\"entry_price\")), \"exit_price\": _num(d.get(\"exit_price\")),\n            \"entry_ts\": _int(d.get(\"entry_time\")), \"exit_ts\": _int(d.get(\"exit_time\")),\n            \"gross\": gross, \"charges\": ch, \"net\": net if net is not None else gross,\n            \"charges_est\": bool(d.get(\"charges_est\")), \"reason\": str(d.get(\"exit_reason\") or \"\")[:60],\n            \"group_id\": str(d.get(\"group_id\"))[:80] if d.get(\"group_id\") else None}\n\n\ndef read_all() -> List[Dict[str, Any]]:\n    \"\"\"Every closed LIVE leg, as Analytics sees it (all dates, all strategies).\"\"\"\n    try:\n        from app.api import trade_history_routes as TH\n        rows = TH._with_charges(TH._query_trades(None, None, None))\n    except Exception:\n        return []\n    out = []\n    for d in rows:\n        try:\n            r = row_of(d)\n        except Exception:\n            r = None\n        if r:\n            out.append(r)\n    return out\n\n\ndef _hash(r: Dict[str, Any]) -> str:\n    return hashlib.sha1(json.dumps(r, sort_keys=True, default=str).encode()).hexdigest()\n\n\nclass Ledger:\n    \"\"\"take(now) → the rows to send now (scanning when due); acked(rows) after the droplet stored them.\"\"\"\n\n    def __init__(self, reader: Optional[Callable[[], List[Dict[str, Any]]]] = None):\n        self.reader = reader          # None = read_all, looked up at each scan\n        self.sent: Dict[str, str] = {}       # trade id → hash of the form the droplet has\n        self.pending: List[Dict[str, Any]] = []\n        self.next_scan = 0.0\n\n    def take(self, now: float) -> List[Dict[str, Any]]:\n        if not self.pending and now >= self.next_scan:\n            self.next_scan = now + SCAN_S\n            try:\n                rows = (self.reader or read_all)() or []\n            except Exception:\n                rows = []\n            self.pending = [r for r in rows if self.sent.get(r[\"trade_id\"]) != _hash(r)]\n        return self.pending[:BATCH]\n\n    def acked(self, rows: List[Dict[str, Any]]) -> None:\n        done = {r[\"trade_id\"] for r in rows}\n        for r in rows:\n            self.sent[r[\"trade_id\"]] = _hash(r)\n        self.pending = [r for r in self.pending if r[\"trade_id\"] not in done]\n\n    def refused(self, now: float) -> None:\n        \"\"\"The droplet did not take them (older server): try again at the next scan, not every tick.\"\"\"\n        self.pending = []\n        self.next_scan = now + SCAN_S\n"
}

args = sys.argv[1:]


def say(m):
    print(m, flush=True)


def die(m):
    say("✗ " + m)
    sys.exit(1)


repo = os.getcwd()
if "--repo" in args:
    repo = os.path.abspath(args[args.index("--repo") + 1])
if not os.path.isdir(os.path.join(repo, "backend")) or not os.path.isdir(os.path.join(repo, "monitor_server")):
    die(f"{repo} is not the scalp-app repo — pass --repo PATH")
say(f"repo: {repo}\nfence: {FENCE}")


def rp(rel):
    return os.path.join(repo, rel)


def read(rel):
    with open(rp(rel), encoding="utf-8") as f:
        return f.read()


def write(rel, s):
    os.makedirs(os.path.dirname(rp(rel)), exist_ok=True)
    with open(rp(rel), "w", encoding="utf-8", newline="\n") as f:
        f.write(s)


def bak(rel):
    return rp(rel) + f".bak-{FENCE}"


def mirror(rel, s):
    """The desktop build copy (git-ignored), when that tree exists."""
    for src, dst in BUILD_COPIES.items():
        if rel.startswith(src) and os.path.isdir(rp(dst)):
            write(dst + rel[len(src):], s)


TARGETS = sorted(set(EDITS) | set(SPANS))

if "--rollback" in args:
    n = 0
    for rel in TARGETS:
        if os.path.exists(bak(rel)):
            shutil.move(bak(rel), rp(rel))
            mirror(rel, read(rel))
            n += 1
    for rel in NEW_FILES:
        if os.path.exists(rp(rel)):
            os.remove(rp(rel))
            n += 1
    say(f"rolled back {n} file(s)")
    sys.exit(0)

if PARENT and PARENT not in read(PARENT_FILE):
    die(f"parent fence {PARENT} not found in {PARENT_FILE}")
if all(FENCE in read(rel) for rel in TARGETS) and all(os.path.exists(rp(rel)) for rel in NEW_FILES):
    say("already applied — nothing to do")
    sys.exit(0)
st = subprocess.run(["git", "status", "--porcelain", "--"] + TARGETS + list(NEW_FILES), cwd=repo, capture_output=True, text=True).stdout
dirty = [ln for ln in st.splitlines() if ln[:2].strip() and ln[:2] != "??"]
if dirty and "--force" not in args:
    die("uncommitted changes in a target file (an M is a stop sign):\n" + "\n".join(dirty) + "\n  commit or stash them, or --force")
for rel, spans in SPANS.items():
    s = read(rel)
    if FENCE in s:
        continue
    for start, end, _new in spans:
        if s.count(start) != 1 or s.count(end) != 1 or s.index(start) > s.index(end):
            die(f"{rel}: the block to replace is not where expected ({s.count(start)} start / {s.count(end)} end markers)")
for rel, eds in EDITS.items():
    s = read(rel)
    for old, new, count in eds:
        if new in s:
            continue
        if s.count(old) != count:
            die(f"{rel}: expected {count} occurrence(s) of an anchor, found {s.count(old)}:\n{old[:200]}")
say("preflight ok")

for rel in TARGETS:
    s = read(rel)
    if not os.path.exists(bak(rel)):
        shutil.copy2(rp(rel), bak(rel))
    if rel in SPANS and FENCE not in s:
        for start, end, new in SPANS[rel]:
            a, b = s.index(start), s.index(end)
            s = s[:a] + new + s[b:]
    for old, new, count in EDITS.get(rel, []):
        if new not in s:
            s = s.replace(old, new)
    write(rel, s)
    mirror(rel, s)
    say(f"  ✓ {rel}")
for rel, content in NEW_FILES.items():
    write(rel, content)
    mirror(rel, content)
    if rel.startswith("scripts/"):
        os.chmod(rp(rel), 0o755)
    say(f"  ✓ {rel} (new)")

if "--skip-tests" not in args:
    home = tempfile.mkdtemp(prefix="apply_" + FENCE.lower() + "_home_")
    env = dict(os.environ, HOME=home, USERPROFILE=home, SCALP_TEST_MODE="1", TMPDIR=home)
    failed = []
    for cwd, cmd in TESTS:
        say(f"  test {' '.join(cmd)}  (in {cwd})")
        env["PYTHONPATH"] = rp(cwd)
        r = subprocess.run([sys.executable if c == "python3" else c for c in cmd], cwd=rp(cwd), env=env,
                           capture_output=True, text=True, timeout=1200)
        if r.returncode != 0:
            failed.append(" ".join(cmd))
            say(r.stdout[-4000:] + r.stderr[-2000:])
    shutil.rmtree(home, ignore_errors=True)
    if failed:
        die("tests failed: " + ", ".join(failed) + "  (files are patched; --rollback undoes)")
    say("tests passed")

say(f"\n✓ {FENCE} applied.")
