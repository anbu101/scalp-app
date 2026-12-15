#!/usr/bin/env python3
"""FLEET_DAY_RANGE_20261215 — Fleet Monitor: the Day summary for a period, and Trades in order.

TD-239: Day summary gets From / To (and quick picks: Today, This week, This month, Last 30 days). A period adds up
each machine's Daily Summary (its last snapshot of each day): fleet booked / after charges, a card per machine with
its strategies, and one row per day (newest first, each linking to that day). One day (?day= or From = To) shows
exactly as before, open legs and all. A span past a year is cut to 366 days.
DEF-180: Trades were sorted by "latest of exit or entry", which matched neither the In nor the Out column and looked
unsorted. Now newest entry first; a trade's legs together (open legs first); the CSV follows the same order.
Tests monitor_server/test_monitor_server.py (TC-MONSRV-0133..0134). Fleet Monitor only: no app release needed;
goes live with the next Fleet Monitor deploy (monitor_server/deploy-monitor.command).
Usage: python3 apply_fleet_day_range.py [--repo PATH] [--skip-tests] | --rollback
"""
import os
import shutil
import subprocess
import sys
import tempfile

FENCE = 'FLEET_DAY_RANGE_20261215'
PARENT = 'TG_CHANNEL_20261215'
PARENT_FILE = 'monitor_server/pages.py'
TESTS = [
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
 "monitor_server/store.py": [
  [
   "    sql += \" ORDER BY COALESCE(exit_ts, entry_ts) DESC LIMIT ?\"\n",
   "    # ── FLEET_DAY_RANGE_20261215 ── (DEF-180) newest ENTRY first, the \"In\" column: a trade's legs sit together (open legs first,\n    # then the latest exit); was the latest of exit/entry, which matched neither column and looked unsorted\n    sql += (\" ORDER BY COALESCE(entry_ts, exit_ts, 0) DESC, device_key, strategy_id,\"\n            \" COALESCE(exit_ts, 9000000000000) DESC, leg_id LIMIT ?\")\n",
   1
  ],
  [
   "def event_counts(day: str) -> Dict[str, Dict[str, int]]:\n    \"\"\"Per device: trade events streamed that day (for the summary's check).\"\"\"\n    start = datetime.strptime(day, \"%Y-%m-%d\").replace(tzinfo=IST).timestamp()\n    out: Dict[str, Dict[str, int]] = {}\n    for r in _rows(f\"SELECT device_key, kind, COUNT(*) AS n FROM events WHERE ts>=? AND ts<? AND {IN_FLEET}\"   # ── FLEET_MEMBERSHIP_20261127 ──\n                   \" GROUP BY device_key, kind\", (start, start + 86400)):\n",
   "def day_summaries_between(day_from: str, day_to: str) -> List[Dict[str, Any]]:\n    \"\"\"── FLEET_DAY_RANGE_20261215 ── (TD-239) every in-fleet machine's day summary from day_from to day_to (both included),\n    oldest day first: the Day summary page adds them up for a period.\"\"\"\n    out = []\n    for r in _rows(f\"SELECT * FROM day_summary WHERE day>=? AND day<=? AND {IN_FLEET} ORDER BY day, device_key\",\n                   (day_from, day_to)):\n        try:\n            r[\"totals\"] = json.loads(r[\"totals\"] or \"{}\")\n            r[\"rows\"] = json.loads(r[\"rows\"] or \"[]\")\n        except Exception:\n            r[\"totals\"], r[\"rows\"] = {}, []\n        out.append(r)\n    return out\n\n\ndef event_counts(day: str, day_to: Optional[str] = None) -> Dict[str, Dict[str, int]]:\n    \"\"\"Per device: trade events streamed that day (for the summary's check); with day_to, from day to day_to\n    (both included). ── FLEET_DAY_RANGE_20261215 ──\"\"\"\n    start = datetime.strptime(day, \"%Y-%m-%d\").replace(tzinfo=IST).timestamp()\n    end = datetime.strptime(day_to or day, \"%Y-%m-%d\").replace(tzinfo=IST).timestamp() + 86400\n    out: Dict[str, Dict[str, int]] = {}\n    for r in _rows(f\"SELECT device_key, kind, COUNT(*) AS n FROM events WHERE ts>=? AND ts<? AND {IN_FLEET}\"   # ── FLEET_MEMBERSHIP_20261127 ──\n                   \" GROUP BY device_key, kind\", (start, end)):\n",
   1
  ]
 ],
 "monitor_server/server.py": [
  [
   "    today = pages.now_ist_day()\n    day = _day(day, today)\n    return pages.day_page(u, store.devices(), store.day_summaries(day), store.event_counts(day), day,\n                          badge=_badge(), partial=_partial(request), live=day == today)\n",
   "    today = pages.now_ist_day()\n    # ── FLEET_DAY_RANGE_20261215 ── (TD-239) a period: ?from=&to= (both included, at most 366 days); ?day= or from == to is one\n    # day, shown as before (open legs and all)\n    q = request.query_params\n    d_from = _day(q.get(\"from\", \"\") or day, today)\n    d_to = _day(q.get(\"to\", \"\"), d_from)\n    if d_to < d_from:\n        d_from, d_to = d_to, d_from\n    if (datetime.strptime(d_to, \"%Y-%m-%d\") - datetime.strptime(d_from, \"%Y-%m-%d\")).days > 365:\n        d_from = (datetime.strptime(d_to, \"%Y-%m-%d\") - timedelta(days=365)).strftime(\"%Y-%m-%d\")\n    if d_from != d_to:\n        return pages.day_range_page(u, store.devices(), store.day_summaries_between(d_from, d_to),\n                                    store.event_counts(d_from, d_to), d_from, d_to, badge=_badge(),\n                                    partial=_partial(request), live=d_to == today)\n    day = d_from\n    return pages.day_page(u, store.devices(), store.day_summaries(day), store.event_counts(day), day,\n                          badge=_badge(), partial=_partial(request), live=day == today)\n",
   1
  ]
 ],
 "monitor_server/pages.py": [
  [
   "    filt = (f'<form class=\"filters\" method=\"get\"><label>Day<input type=\"date\" name=\"day\" value=\"{e(day)}\"></label>'\n            f'<button class=\"p\">Show</button></form>')\n    cards, fleet_r, fleet_n = [], 0.0, 0.0\n",
   "    filt = _day_filters(day, day)   # ── FLEET_DAY_RANGE_20261215 ── From / To: pick a period\n    cards, fleet_r, fleet_n = [], 0.0, 0.0\n",
   1
  ],
  [
   "# ── LOG_AGENT_20261215 ── (TD-235) the nightly health reports written by the scheduled Claude task\n",
   "# ── FLEET_DAY_RANGE_20261215 ── (TD-239) the Day summary for a period\ndef _day_filters(d_from: str, d_to: str) -> str:\n    \"\"\"From / To and quick picks (today, this week from Monday, this month, last 30 days).\"\"\"\n    from datetime import timedelta\n    t = datetime.strptime(now_ist_day(), \"%Y-%m-%d\")\n    picks = ((\"Today\", t, t), (\"This week\", t - timedelta(days=t.weekday()), t),\n             (\"This month\", t.replace(day=1), t), (\"Last 30 days\", t - timedelta(days=29), t))\n    links = \"\".join(f'<a href=\"/day?{urlencode({\"from\": a.strftime(\"%Y-%m-%d\"), \"to\": b.strftime(\"%Y-%m-%d\")})}\">{n}</a>'\n                       for n, a, b in picks)\n    return (f'<form class=\"filters\" method=\"get\"><label>From<input type=\"date\" name=\"from\" value=\"{e(d_from)}\"></label>'\n            f'<label>To<input type=\"date\" name=\"to\" value=\"{e(d_to)}\"></label>'\n            f'<button class=\"p\">Show</button>{links}</form>')\n\n\ndef _f(v: Any) -> float:\n    try:\n        return float(v or 0)\n    except Exception:\n        return 0.0\n\n\ndef day_range_page(user, devs, sums, counts, d_from, d_to, badge: int = 0, partial: bool = False,\n                   live: bool = False) -> str:\n    \"\"\"Booked (realised) P&L, charges and closed trades added up over the days from d_from to d_to, from each\n    machine's last snapshot of each day (the app's Daily Summary): fleet totals, a card per machine with its\n    strategies, and one row per day. Open legs are a single day's matter: pick a day to see them.\"\"\"\n    labels = {d[\"key\"]: d[\"label\"] for d in devs}\n    per_dev: Dict[str, Dict[str, Any]] = {}\n    per_day: Dict[str, Dict[str, Any]] = {}\n    for s in sums:\n        t = s[\"totals\"] or {}\n        r_, ch, n = _f(t.get(\"realised\")), _f(t.get(\"charges\")), int(_f(t.get(\"closed_trades\")))\n        m = per_dev.setdefault(s[\"device_key\"], {\"r\": 0.0, \"ch\": 0.0, \"n\": 0, \"days\": 0, \"ts\": 0.0, \"st\": {}})\n        m[\"r\"] += r_\n        m[\"ch\"] += ch\n        m[\"n\"] += n\n        m[\"days\"] += 1\n        m[\"ts\"] = max(m[\"ts\"], _f(s.get(\"ts\")))\n        for row in s[\"rows\"] or []:\n            if not (_f(row.get(\"closed_trades\")) or _f(row.get(\"realised\"))):\n                continue\n            st = m[\"st\"].setdefault(str(row.get(\"codename\") or row.get(\"id\")), [0, 0.0])\n            st[0] += int(_f(row.get(\"closed_trades\")))\n            st[1] += _f(row.get(\"realised\"))\n        d = per_day.setdefault(s[\"day\"], {\"r\": 0.0, \"ch\": 0.0, \"n\": 0, \"m\": 0})\n        d[\"r\"] += r_\n        d[\"ch\"] += ch\n        d[\"n\"] += n\n        d[\"m\"] += 1\n    fleet_r = sum(m[\"r\"] for m in per_dev.values())\n    fleet_ch = sum(m[\"ch\"] for m in per_dev.values())\n    cards = []\n    for key, m in sorted(per_dev.items(), key=lambda kv: labels.get(kv[0], \"\")):\n        c = counts.get(key, {})\n        rows = \"\".join(f'<tr><td><b>{e(name)}</b></td><td class=\"r\">{v[0]}</td><td class=\"r\">{money(v[1])}</td></tr>'\n                       for name, v in sorted(m[\"st\"].items(), key=lambda kv: -kv[1][1]))\n        cards.append(\n            f'<div class=\"card\"><h3>{e(labels.get(key, key[:8]))}</h3>'\n            f'<div class=\"meta\">{m[\"days\"]} day(s) reported · last snapshot {dt(m[\"ts\"])} IST · events streamed: '\n            f'{c.get(\"TRADE_ENTRY\", 0) + c.get(\"GROUP_ENTRY\", 0)} entries, {c.get(\"TRADE_EXIT\", 0) + c.get(\"GROUP_EXIT\", 0)} exits, '\n            f'{c.get(\"CRITICAL\", 0) + c.get(\"ORDER_REJECTED\", 0)} critical</div>'\n            f'<div class=\"nums\"><div><small>Booked (realised)</small>{money(m[\"r\"])}</div>'\n            f'<div><small>Charges</small>{money(-m[\"ch\"])}</div>'\n            f'<div><small>Net after charges</small>{money(m[\"r\"] - m[\"ch\"])}</div>'\n            f'<div><small>Closed trades</small>{m[\"n\"]}</div>'\n            f'<div><small>Days reported</small>{m[\"days\"]}</div>'\n            f'<div><small>Net per day</small>{money((m[\"r\"] - m[\"ch\"]) / m[\"days\"]) if m[\"days\"] else \"—\"}</div></div>'\n            + (f'<div class=\"tbl\"><table><tr><th>Strategy</th><th class=\"r\">Closed</th><th class=\"r\">Booked</th></tr>'\n               f'{rows}</table></div>' if rows else '<p class=\"muted\">No live trades.</p>') + '</div>')\n    day_rows = \"\".join(\n        f'<tr><td><a href=\"/day?day={e(k)}\">{e(k)}</a></td><td class=\"r\">{d[\"m\"]}</td><td class=\"r\">{d[\"n\"]}</td>'\n        f'<td class=\"r\">{money(d[\"r\"])}</td><td class=\"r\">{money(-d[\"ch\"])}</td><td class=\"r\">{money(d[\"r\"] - d[\"ch\"])}</td></tr>'\n        for k, d in sorted(per_day.items(), reverse=True))\n    by_day = (f'<div class=\"box mt\"><h4>BY DAY <span class=\"muted\">newest first · open a day for its open legs</span></h4>'\n              f'<div class=\"tbl\"><table><tr><th>Day</th><th class=\"r\">Machines</th><th class=\"r\">Closed</th>'\n              f'<th class=\"r\">Booked</th><th class=\"r\">Charges</th><th class=\"r\">Net after charges</th></tr>{day_rows}'\n              f'<tr><td><b>Total</b></td><td></td><td class=\"r\"><b>{sum(d[\"n\"] for d in per_day.values())}</b></td>'\n              f'<td class=\"r\">{money(fleet_r)}</td><td class=\"r\">{money(-fleet_ch)}</td>'\n              f'<td class=\"r\">{money(fleet_r - fleet_ch)}</td></tr></table></div></div>' if day_rows else \"\")\n    body = ('<h1>Day summary</h1>' + _day_filters(d_from, d_to)\n            + f'<p class=\"muted\">{e(d_from)} to {e(d_to)} · {len(per_day)} day(s) with a summary</p>'\n            + f'<div class=\"kgrid\">{_kpi(\"Fleet booked (LIVE)\", money(fleet_r), \"before charges\")}'\n            f'{_kpi(\"After charges\", money(fleet_r - fleet_ch))}{_kpi(\"Machines reporting\", str(len(per_dev)))}</div>'\n            '<div class=\"mt\"></div>'\n            + (f'<div class=\"cards\">{\"\".join(cards)}</div>' if cards else\n               '<div class=\"box\"><p class=\"empty\">No snapshot in this period.</p></div>')\n            + by_day\n            + '<p class=\"foot\">Booked = realised P&amp;L of trades closed in the period, before charges: each day\\'s '\n              'Daily Summary (the machine\\'s last snapshot of that day) added up. Open legs are not counted; open a '\n              'single day to see them.</p>')\n    return layout(\"Day summary\", body, user, \"/day\", live=live, badge=badge, partial=partial)\n\n\n# ── LOG_AGENT_20261215 ── (TD-235) the nightly health reports written by the scheduled Claude task\n",
   1
  ],
  [
   "    note = ('<p class=\"foot\">Read from each machine\\'s trade tables (the same numbers as its Dashboard); '\n            'net is after charges where the machine has them.</p>')\n",
   "    note = ('<p class=\"foot\">Read from each machine\\'s trade tables (the same numbers as its Dashboard); '\n            'net is after charges where the machine has them. Newest entry first.</p>')   # ── FLEET_DAY_RANGE_20261215 ──\n",
   1
  ]
 ],
 "monitor_server/test_monitor_server.py": [
  [
   "\n\nuv.should_exit = True\n",
   "\n\n# ── FLEET_DAY_RANGE_20261215 ── (TD-239, DEF-180) Day summary for a period; Trades in entry order\ndev(\"RGA\", \"Range A\", False, time.time())\ndev(\"RGB\", \"Range B\", False, time.time())\nwith store.conn() as c:\n    c.execute(\"UPDATE devices SET membership='in' WHERE key IN ('RGA', 'RGB')\")\n    for k, d, tot, rows in [\n            (\"RGA\", \"2026-10-05\", {\"realised\": 1000, \"charges\": 100, \"closed_trades\": 2},\n             [{\"id\": \"IC_V4\", \"codename\": \"Icefield\", \"realised\": 1000, \"closed_trades\": 2}]),\n            (\"RGA\", \"2026-10-06\", {\"realised\": -400, \"charges\": 50, \"closed_trades\": 1},\n             [{\"id\": \"IC_V4\", \"codename\": \"Icefield\", \"realised\": -400, \"closed_trades\": 1},\n              {\"id\": \"VET_V1\", \"codename\": \"Velvet\", \"state\": \"IDLE\", \"realised\": 0, \"closed_trades\": 0}]),\n            (\"RGA\", \"2026-10-08\", {\"realised\": 300, \"charges\": 20, \"closed_trades\": 1},\n             [{\"id\": \"VET_V1\", \"codename\": \"Velvet\", \"realised\": 300, \"closed_trades\": 1}]),\n            (\"RGB\", \"2026-10-06\", {\"realised\": 2000, \"charges\": 200, \"closed_trades\": 3},\n             [{\"id\": \"IC_V4\", \"codename\": \"Icefield\", \"realised\": 2000, \"closed_trades\": 3}]),\n            (\"RGA\", \"2026-10-09\", {\"realised\": 5000, \"charges\": 1, \"closed_trades\": 9}, [])]:\n        c.execute(\"INSERT OR REPLACE INTO day_summary (device_key, day, ts, totals, rows) VALUES (?,?,?,?,?)\",\n                  (k, d, time.time(), _json.dumps(tot), _json.dumps(rows)))\nrg = admin.get(\"/day?from=2026-10-05&to=2026-10-08\")\nrg_rev = admin.get(\"/day?from=2026-10-08&to=2026-10-05\")\nrg_one = admin.get(\"/day?day=2026-10-06\")\nrg_long = admin.get(\"/day?from=2020-01-01&to=2026-10-08\")\ncardA = rg.text[rg.text.find(\"<h3>Range A</h3>\"):rg.text.find(\"<h3>Range B</h3>\")]\ncheck(\"TC-MONSRV-0133 Day summary for a period (From / To): booked, charges and net after charges added up over \"\n      \"the days for the fleet, each machine (with its strategies) and one row per day newest first linking to that \"\n      \"day; a day outside the period is left out; From after To is swapped; one day still shows open legs; a span \"\n      \"past a year is cut to 366 days\",\n      rg.status_code == 200 and \"Fleet booked (LIVE)\" in rg.text and \"+₹2,900\" in rg.text and \"+₹2,530\" in rg.text\n      and \"2026-10-05 to 2026-10-08\" in rg.text and \"3 day(s) with a summary\" in rg.text\n      and \"3 day(s) reported\" in cardA and \"<b>Icefield</b></td><td class=\\\"r\\\">3</td>\" in cardA and \"+₹600\" in cardA\n      and \"<b>Velvet</b>\" in cardA and \"+₹5,000\" not in rg.text\n      and rg.text.find('href=\"/day?day=2026-10-08\"') < rg.text.find('href=\"/day?day=2026-10-06\"')\n      < rg.text.find('href=\"/day?day=2026-10-05\"') and \"BY DAY\" in rg.text\n      and rg_rev.text.count(\"+₹2,900\") == rg.text.count(\"+₹2,900\")\n      and rg_one.status_code == 200 and \"Open P&amp;L (not booked)\" in rg_one.text and \"BY DAY\" not in rg_one.text\n      and 'name=\"from\" value=\"2026-10-06\"' in rg_one.text and 'name=\"to\" value=\"2026-10-06\"' in rg_one.text\n      and \"2025-10-08 to 2026-10-08\" in rg_long.text,\n      (rg.status_code, rg.text[-2500:], rg_long.text[:200]))\n\nE0 = 1789000000   # a fixed epoch: legs entered at E0 + n minutes\nwith store.conn() as c:\n    c.execute(\"INSERT OR REPLACE INTO devices (key, label, tier, first_seen, last_seen, epoch, relay, membership) \"\n              \"VALUES ('ORD', 'Order Mac', 'STANDARD', ?, ?, 'E', 0, 'in')\", (time.time(), time.time()))\nstore.store_snapshot(\"ORD\", {\"day\": store.ist_day(E0), \"totals\": {}, \"rows\": [], \"legs\": [\n    {\"id\": \"L1\", \"strategy_id\": \"VET_V1\", \"symbol\": \"A1\", \"entry_ts\": E0, \"exit_ts\": E0 + 9000, \"net\": -1},\n    {\"id\": \"L2\", \"strategy_id\": \"IC_V4\", \"symbol\": \"B1\", \"entry_ts\": E0 + 600, \"exit_ts\": E0 + 1200, \"net\": 2},\n    {\"id\": \"L3\", \"strategy_id\": \"IC_V4\", \"symbol\": \"B2\", \"entry_ts\": E0 + 600, \"open\": True},\n    {\"id\": \"L4\", \"strategy_id\": \"TMA_V2\", \"symbol\": \"C1\", \"entry_ts\": E0 + 300, \"exit_ts\": E0 + 400, \"net\": 3},\n    {\"id\": \"L5\", \"strategy_id\": \"VET_V1\", \"symbol\": \"D1\", \"entry_ts\": E0 - 86400, \"exit_ts\": E0 + 60, \"net\": 4}]},\n    time.time())\nod = [r[\"data\"][\"symbol\"] for r in store.legs(store.ist_day(E0), store.ist_day(E0), \"ORD\", None)]\ntp = admin.get(f\"/trades?device=ORD&from={store.ist_day(E0)}&to={store.ist_day(E0)}\").text\ncheck(\"TC-MONSRV-0134 Trades are listed newest entry first (the In column), a trade's legs together with its open \"\n      \"legs first; a leg carried from the day before comes last; the page and the CSV follow the same order\",\n      od == [\"B2\", \"B1\", \"C1\", \"A1\", \"D1\"]\n      and tp.find(\">B2<\") < tp.find(\">B1<\") < tp.find(\">C1<\") < tp.find(\">A1<\") < tp.find(\">D1<\") and tp.find(\">B2<\") > 0\n      and \"Newest entry first\" in tp, (od, tp[-1500:]))\n\n\nuv.should_exit = True\n",
   1
  ],
  [
   "#                                        ── FLEET_MTM_AND_SUMMARY_20261127 ── 0019/0047/0053 reworded (MTM; booked-first summary), 0074\n",
   "#                                        ── FLEET_MTM_AND_SUMMARY_20261127 ── 0019/0047/0053 reworded (MTM; booked-first summary), 0074\n#                                        ── FLEET_DAY_RANGE_20261215 ── (TD-239, DEF-180) TC-MONSRV-0133…0134\n",
   1
  ]
 ]
}

NEW_FILES = {}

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
