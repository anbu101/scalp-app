#!/usr/bin/env python3
# apply_angel_slow.py — fence ANGEL_SLOW_20261229 (TD-412, DEF-397)
# 29 Dec 2026, Anbu: "My app is not loading". The Mac's network did not find Angel One's address; each read of its positions and balance hung for more
# than 45 seconds, new ones started every few seconds, and they held all six connections of the window: the Dashboard stayed on "loading".
#   Backend  Today's positions and Angel One's balance wait at most 2.5 seconds for Angel One, and ask it only once at a time. A missed answer, or one
#            that cannot be read: the last good one while it is younger than a minute; after that none, and "partial" says so (as before).
#   Window   The reads that the header and today's positions repeat are given up after 8 seconds; the header asks a new round only after the last one.
#   Orders, stops, KILL and the broker check read Angel One as before: nothing of them is touched.
#   New: backend/app/brokers/page_read.py, its suite test_page_read.py, frontend/scripts/test_api_poll.mjs.
# Run: python3 apply_angel_slow.py   Undo: --rollback   Flags: --repo PATH, --skip-tests, --force
import os, shutil, signal, subprocess, sys, tempfile
FENCE = 'ANGEL_SLOW_20261229'
PARENTS = {'backend/app/api/positions_routes.py': 'UI_CHECK_20261228',
           'backend/app/api/acc2_routes.py': 'ACC2_W3',
           'frontend/src/api.js': 'UI_SAY_IT_20261225',
           'frontend/src/App.jsx': 'UI_SAY_IT_20261225'}
BUILD = {"backend/": "desktop/src-tauri/backend/", "frontend/": "desktop/src-tauri/frontend/"}
args = sys.argv[1:]
USAGE = "usage: python3 apply_angel_slow.py [--rollback] [--skip-tests] [--force] [--repo PATH]"
if "-h" in args or "--help" in args: print(USAGE); sys.exit(0)
_known = {"--rollback", "--skip-tests", "--force", "--repo"}
_bad = [a for i, a in enumerate(args) if a not in _known and not (i > 0 and args[i - 1] == "--repo")]
if _bad or (args and args[-1] == "--repo"):
    print("x unknown or incomplete argument: " + " ".join(_bad or ["--repo"]) + " (nothing was changed)"); print(USAGE); sys.exit(2)
repo = os.path.abspath(args[args.index("--repo") + 1]) if "--repo" in args else os.getcwd()
def die(m): print("x " + m); sys.exit(1)
if not os.path.isdir(os.path.join(repo, "backend", "app")): die("not the scalp-app repo")
TESTS = ["backend/app/brokers/test_page_read.py", "backend/app/api/test_positions_blend.py", "backend/app/api/test_acc2_fno_scope.py",
         "backend/app/execution/test_angel_no_answer.py", "backend/app/execution/test_angel_pause.py", "frontend/scripts/test_api_poll.mjs",
         "frontend/scripts/test_kit_state.mjs", "frontend/scripts/test_position_pnl.mjs"]
NEED_NPM = [t for t in TESTS if t.endswith(".mjs")]
EDITS = {
    'backend/app/api/acc2_routes.py': [
        ('\nfrom app.config.account_bindings import (\n',
         '\nfrom app.brokers.page_read import PageRead   # ── ANGEL_SLOW_20261229 ──\nfrom app.config.account_bindings import (\n'),
        ('router = APIRouter(prefix="/api/acc2", tags=["acc2"])\n\n',
         'router = APIRouter(prefix="/api/acc2", tags=["acc2"])\n_FUNDS_READ, _STATUS_READ = PageRead("angel-funds"), PageRead("angel-status")   # ── ANGEL_SLOW_20261229 ──\n\n\ndef _read_funds() -> dict:\n    from app.execution.executor_factory import _get_angel_executor\n    f = _get_angel_executor().get_funds()\n    if f is None:                                          # get_funds has written why\n        raise RuntimeError("no balance")\n    return f\n\n'),
        ('def get_status():\n    mgr = get_angel_manager()\n    creds = load_credentials()\n',
         'def get_status():\n    # ── ANGEL_SLOW_20261229 ── after a start the first question logs in, and a login may hang: at most 2.5 seconds, then "not connected" with the reason\n    st, why = _STATUS_READ.get(lambda: get_angel_manager().status())\n    creds = load_credentials()\n'),
        ('        **mgr.status(),\n',
         '        **(st or {"broker": "ANGELONE", "connected": False, "last_login": None, "last_error": why}),\n        "waiting": st is None,                      # the login is still going on: ask again\n'),
        ('        from app.execution.executor_factory import _get_angel_executor\n        if load_credentials() is None:\n',
         '        creds = load_credentials()\n        if creds is None:\n'),
        ('        f = _get_angel_executor().get_funds()\n',
         '        # ── ANGEL_SLOW_20261229 ── (DEF-397) at most 2.5 seconds; a missed answer: the last one, up to a minute old\n        f, _why = _FUNDS_READ.get(_read_funds, who=creds.get("client_code"))\n'),
    ],
    'backend/app/api/positions_routes.py': [
        ('from fastapi import APIRouter\nfrom app.brokers.zerodha_auth import get_kite\n',
         'from fastapi import APIRouter\nfrom app.brokers.page_read import PageRead   # ── ANGEL_SLOW_20261229 ──\nfrom app.brokers.zerodha_auth import get_kite\n'),
        ('router = APIRouter(tags=["positions"])\n\n',
         'router = APIRouter(tags=["positions"])\n_ANGEL_READ = PageRead("angel-positions")   # ── ANGEL_SLOW_20261229 ── Angel One may be slow; this page is not\n\n'),
        ('        if load_credentials() is None:\n',
         '        creds = load_credentials()\n        if creds is None:\n'),
        ('        rows = _get_angel_executor().get_open_positions()\n',
         '        # ── ANGEL_SLOW_20261229 ── (DEF-397) at most 2.5 seconds; a missed answer: the last one, up to a minute old\n        rows, why = _ANGEL_READ.get(lambda: _get_angel_executor().positions_for_page(), who=creds.get("client_code"))\n'),
        ('        write_audit_log(f"[POSITIONS][ACC2][WARN] Angel read failed ERR={e}")\n',
         '        rows, why = None, e\n    if why is not None:\n        write_audit_log(f"[POSITIONS][ACC2][WARN] Angel read failed ERR={why}")\n'),
        ('            from app.execution.executor_factory import get_angel_manager\n            angel["connected"] = get_angel_manager().is_trade_ready()\n',
         '            from app.execution.executor_factory import angel_manager_if_up   # ── ANGEL_SLOW_20261229 ── the first login may hang; the read above has started it\n            mgr = angel_manager_if_up()\n            angel["connected"] = mgr is not None and mgr.is_trade_ready()\n'),
    ],
    'backend/app/api/test_acc2_fno_scope.py': [
        ('    def get_open_positions(self): return list(ANGEL)\n\n',
         '    def get_open_positions(self): return list(ANGEL)\n    positions_for_page = get_open_positions               # ── ANGEL_SLOW_20261229 ──\n\n'),
        ('    get_angel_manager=lambda: _AM())\n',
         '    get_angel_manager=lambda: _AM(), angel_manager_if_up=lambda: _AM())   # ── ANGEL_SLOW_20261229 ── angel_manager_if_up\n'),
        ('_fx.loader.exec_module(sys.modules["app.utils.fo_exchange"])\n\n',
         '_fx.loader.exec_module(sys.modules["app.utils.fo_exchange"])\n\n# ── ANGEL_SLOW_20261229 ── how the route waits for Angel One: the real file, it imports nothing of the app\nfor _n, _f in (("app.brokers.page_read", "brokers/page_read.py"),):\n    _sp = importlib.util.spec_from_file_location(_n, HERE.parent / _f)\n    sys.modules[_n] = importlib.util.module_from_spec(_sp)\n    _sp.loader.exec_module(sys.modules[_n])\n\n'),
    ],
    'backend/app/execution/angel_executor.py': [
        ('\n    def get_funds(self) -> Optional[Dict]:\n',
         '\n    # ── ANGEL_SLOW_20261229 ── for pages: a refusal ({"status": false, "data": null}) is not "no positions" and not ₹0\n    def _get_ok(self, url: str, op: str) -> dict:\n        body = self._get(url, op)\n        if body.get("status") is not True:\n            raise RuntimeError(f"[{op}] Angel One said no: {body.get(\'errorcode\') or body.get(\'errorCode\') or \'\'} {body.get(\'message\') or \'\'}".strip())\n        return body\n\n    def positions_for_page(self) -> List[Dict]:\n        data = self._get_ok(EP_POSITION, "POSITIONS").get("data")\n        return data if isinstance(data, list) else []\n\n    def get_funds(self) -> Optional[Dict]:\n'),
        ('            body = self._get(EP_RMS, "RMS")\n',
         '            body = self._get_ok(EP_RMS, "RMS")\n'),
    ],
    'backend/app/execution/executor_factory.py': [
        ('_angel_executor = None\n\n',
         '_angel_executor = None\n_angel_lock = threading.RLock()    # ── ANGEL_SLOW_20261229 ── the first one asked for logs in; whoever asks meanwhile waits for that login, not for one of its own\n\n'),
        ('        _angel_manager = AngelManager()\n',
         '        with _angel_lock:\n            if _angel_manager is None:\n                _angel_manager = AngelManager()\n    return _angel_manager\n\n\ndef angel_manager_if_up():\n    """── ANGEL_SLOW_20261229 ── For pages: the manager when its first login has ended, else None. Never logs in, never waits."""\n'),
        ('        _angel_executor = AngelOneExecutor(get_angel_manager())\n',
         '        with _angel_lock:\n            if _angel_executor is None:\n                _angel_executor = AngelOneExecutor(get_angel_manager())\n'),
    ],
    'frontend/src/App.jsx': [
        ('import { getStatus, getZerodhaStatus, getAccountBalance, getGuardStatus } from "./api";   // ── UI_SAY_IT_20261225 ── getGuardStatus\nimport { getApiBase } from "./api/base"; // ACC2_D9\n',
         'import { getStatus, getZerodhaStatus, getAccountBalance, getGuardStatus, poll } from "./api";   // ── ANGEL_SLOW_20261229 ── poll   // ── UI_SAY_IT_20261225 ── getGuardStatus\n'),
        ('\n  const pollHealth = useCallback(async () => {\n      try {\n',
         '\n  const asking = useRef(false);   // ── ANGEL_SLOW_20261229 ── one round at a time: a slow broker must not pile up reads\n  const pollHealth = useCallback(async () => {\n      if (asking.current) return;\n      asking.current = true;\n      try {\n'),
        ('          fetch(`${getApiBase()}/api/acc2/status`).then((r) => (r.ok ? r.json() : null)), // ACC2_D9\n          fetch(`${getApiBase()}/api/acc2/funds`).then((r) => (r.ok ? r.json() : null)),  // ACC2_W3\n',
         '          poll("/api/acc2/status"),   // ACC2_D9\n          poll("/api/acc2/funds"),    // ACC2_W3\n'),
        ('      } catch {}\n',
         '      } catch {} finally { asking.current = false; }\n'),
    ],
    'frontend/src/api.js': [
        ('}\n\n// =====================================================\n// SYSTEM STATUS\n',
         '}\n\n// ── ANGEL_SLOW_20261229 ── (TD-412, DEF-397) a read that is asked again every few seconds is given up after GIVE_UP_MS: a window\n// has six connections to the app, and reads that hang took all six, so the Dashboard stayed on "loading".\nexport const GIVE_UP_MS = 8000;\nexport const poll = async (path) => {\n  const stop = new AbortController(), t = setTimeout(() => stop.abort(), GIVE_UP_MS);\n  try { return await api(path, { signal: stop.signal }); } finally { clearTimeout(t); }\n};\n\n// =====================================================\n// SYSTEM STATUS\n'),
        ('  const s = await api("/status");\n',
         '  const s = await poll("/status");   // ── ANGEL_SLOW_20261229 ──\n'),
        ('  api("/zerodha/status");\n',
         '  poll("/zerodha/status");   // ── ANGEL_SLOW_20261229 ──\n'),
        ('    return await api("/zerodha/funds");\n',
         '    return await poll("/zerodha/funds");   // ── ANGEL_SLOW_20261229 ──\n'),
        ('  api("/positions/today");\n',
         '  poll("/positions/today");   // ── ANGEL_SLOW_20261229 ──\n'),
        ('export const getGuardStatus = () => api("/api/guard/status");\n',
         'export const getGuardStatus = () => poll("/api/guard/status");   // ── ANGEL_SLOW_20261229 ──\n'),
    ],
    'frontend/src/components/AngelAccountCard.jsx': [
        ('  useEffect(() => { refresh(); }, []);\n\n',
         '  useEffect(() => { refresh(); }, []);\n  // ── ANGEL_SLOW_20261229 ── the first login of the day is still going on: ask again until it has ended\n  useEffect(() => {\n    if (!status?.waiting) return undefined;\n    const t = setTimeout(refresh, 3000);\n    return () => clearTimeout(t);\n  }, [status]);\n\n'),
        ('  const configured = !!status?.configured;\n\n',
         '  const configured = !!status?.configured;\n  const waiting = configured && !!status?.waiting;\n\n'),
        ('      tone={connected ? "on" : configured ? "you" : "off"} state={connected ? "Signed in" : configured ? "Signed out" : status ? "Not used" : "Not known yet"}\n',
         '      tone={connected ? "on" : waiting ? "off" : configured ? "you" : "off"} state={connected ? "Signed in" : waiting ? "Not known yet" : configured ? "Signed out" : status ? "Not used" : "Not known yet"}\n'),
    ],
}
NEW = {
    'backend/app/brokers/page_read.py':
        '# backend/app/brokers/page_read.py — ── ANGEL_SLOW_20261229 ── (TD-412, DEF-397)\n#\n# A broker read that only a page needs (Angel One\'s balance and positions), so that a broker that does not answer cannot hold the page up.\n# On 29 Dec 2026 the Mac\'s network did not find Angel One\'s address: each read hung for more than 45 seconds, a new one started every 5, and the\n# window\'s six connections were all taken, so the Dashboard stayed on "loading".\n#   One read at a time, in a thread of its own; a page waits WAIT_S for it. No answer, or a failed one: the last good answer while it is younger\n#   than KEEP_S, else none, and the caller says that it is missing. An answer that comes later counts for the next page.\n# For pages only. Whatever decides about orders asks the broker itself (broker_truth, kill_check).\nimport threading\nimport time\nfrom typing import Any, Callable, Optional, Tuple\n\nWAIT_S = 2.5\nKEEP_S = 60.0                      # as the pages keep their own last answer (positionsRead.js)\nAGAIN_S = 60.0                     # a read that is out so long is given up: the next page starts a new one\n\n\nclass _Out:\n    def __init__(self, at: float):\n        self.at, self.end, self.error = at, threading.Event(), None\n\n\nclass PageRead:\n    def __init__(self, name: str, *, wait_s: float = WAIT_S, keep_s: float = KEEP_S, again_s: float = AGAIN_S,\n                 clock: Callable[[], float] = time.time):      # time.time: a Mac\'s monotonic clock stops while it sleeps\n        self.name, self.wait_s, self.keep_s, self.again_s, self._clock = name, wait_s, keep_s, again_s, clock\n        self._lock = threading.Lock()\n        self._who: Any = None      # whose account the answer is of\n        self._out: Optional[_Out] = None\n        self._good: Optional[Tuple[float, Any]] = None\n\n    def get(self, fn: Callable[[], Any], who: Any = None) -> Tuple[Any, Optional[str]]:\n        """(answer, None), or (None, why) when there is none young enough. `who`: another account starts afresh."""\n        with self._lock:\n            if who != self._who:\n                self._who, self._out, self._good = who, None, None\n            out, now = self._out, self._clock()\n            if out is None or not 0 <= now - out.at <= self.again_s:\n                out = self._out = _Out(now)\n                threading.Thread(target=self._read, args=(fn, out), name=f"page-read-{self.name}", daemon=True).start()\n        ended = out.end.wait(self.wait_s)\n        with self._lock:\n            if self._who == who and self._good is not None and 0 <= self._clock() - self._good[0] <= self.keep_s:\n                return self._good[1], None\n        return None, (out.error or "no answer") if ended else f"no answer in {self.wait_s:g} seconds"\n\n    def _read(self, fn: Callable[[], Any], out: _Out) -> None:\n        value = None\n        try:\n            value = fn()\n        except Exception as e:\n            out.error = str(e) or type(e).__name__\n        with self._lock:\n            if self._out is out:   # not given up, and still this account\n                self._out = None\n                if out.error is None:\n                    self._good = (self._clock(), value)\n        out.end.set()\n',
    'backend/app/brokers/test_page_read.py':
        '# backend/app/brokers/test_page_read.py — ── ANGEL_SLOW_20261229 ── (TD-412, DEF-397)\n# A broker that does not answer must not hold up a page. The real PageRead and the real routes /positions/today and /api/acc2/funds;\n# only Kite and Angel One\'s executor are stand-ins, and the waits are short.\n# Run: python3 scripts/run_suites.py backend/app/brokers/test_page_read.py\nimport os\nimport sys\nimport threading\nimport time\nfrom pathlib import Path\n\nsys.path.insert(0, str(Path(__file__).resolve().parents[2]))\nos.environ.setdefault("SCALP_TEST_MODE", "1")\nfrom app.brokers.page_read import PageRead  # noqa: E402\n\nBAD = []\n\n\ndef check(tc, what, ok, got=""):\n    print(f"  {\'✓\' if ok else \'✗\'} {tc}  {what}" + ("" if ok else f"   got: {got}"))\n    if not ok:\n        BAD.append(tc)\n\n\nclass Broker:\n    """answers at once; `hang`: waits for `go`; `fail`: raises."""\n\n    def __init__(self, answer):\n        self.answer, self.asked, self.hang, self.fail, self.go = answer, 0, False, False, threading.Event()\n\n    def __call__(self):\n        self.asked += 1\n        if self.hang:\n            self.go.wait(10)\n        if self.fail:\n            raise RuntimeError("Expecting value: line 1 column 1 (char 0)")\n        return self.answer\n\n\nNOW = [1000.0]\nnew = lambda **kw: PageRead("test", wait_s=0.15, clock=lambda: NOW[0], **kw)\n\n\ndef timed(f):\n    t = time.monotonic()\n    return f(), time.monotonic() - t\n\n\ndef until(f, s=3.0):\n    end = time.monotonic() + s\n    while not f() and time.monotonic() < end:\n        time.sleep(0.01)\n    return f()\n\n\nprint("the read itself")\nb, r = Broker([1]), new()\ncheck("TC-ANGEL-0001", "a broker that answers: its answer, asked anew each time", r.get(b) == ([1], None) and r.get(b) == ([1], None) and b.asked == 2, b.asked)\n\nb.hang = True\n(got, took) = timed(lambda: r.get(b))\ncheck("TC-ANGEL-0002", "it stops answering: the page has the last answer after the short wait", got == ([1], None) and took < 1.0, (got, took))\nfor _ in range(5):\n    r.get(b)\ncheck("TC-ANGEL-0003", "five more pages ask while the first read is out: Angel One is not asked again", b.asked == 3, b.asked)\nNOW[0] += 61\ngot = r.get(b)\ncheck("TC-ANGEL-0004", "the last answer is over a minute old: none, and why", got[0] is None and "no answer" in got[1], got)\ncheck("TC-ANGEL-0005", "a read that is out for over a minute is given up: one new read", b.asked == 4, b.asked)\nb.hang, b.answer = False, [2]\nb.go.set()\ncheck("TC-ANGEL-0006", "it answers again: the next page has the new answer", until(lambda: r.get(b) == ([2], None)), r.get(b))\n\nb, r = Broker([5]), new()\nb.hang = True\nr.get(b)\nb.go.set()\nb.hang = False\nuntil(lambda: r._good is not None)\ncheck("TC-ANGEL-0007", "an answer that comes too late for one page counts for the next", r._good is not None and r._good[1] == [5], r._good)\n\nb, r = Broker([7]), new()\nr.get(b)\nb.fail = True\ncheck("TC-ANGEL-0008", "one answer that cannot be read: the last good one stays", r.get(b) == ([7], None), r.get(b))\nNOW[0] += 61\ngot = r.get(b)\ncheck("TC-ANGEL-0009", "a minute of them: none, with the reason", got[0] is None and "Expecting value" in got[1], got)\n\na, c, r = Broker(["A"]), Broker(["C"]), new()\nr.get(a, who="A1")\nc.hang = True\ngot = r.get(c, who="C1")\ncheck("TC-ANGEL-0010", "another Angel One account: never the first one\'s answer", got[0] is None, got)\nc.go.set()\n\na, c, r = Broker(["A"]), Broker(["C"]), new()\na.hang = True\nr.get(a, who="A1")\nr.get(c, who="C1")\na.go.set()\ntime.sleep(0.1)\ncheck("TC-ANGEL-0011", "the first account\'s late answer does not replace the second one\'s", r._good[1] == ["C"], r._good)\n\na, c, r = Broker(["A"]), Broker(["C"]), new()\na.hang = True\nlate = []\nh = threading.Thread(target=lambda: late.append(r.get(a, who="A1")))\nh.start()\ntime.sleep(0.05)\nr.get(c, who="C1")\nh.join(3)\ncheck("TC-ANGEL-0023", "a page that still waits for the first account does not get the second one\'s answer", late and late[0][0] is None, late)\na.go.set()\n\nb, r = Broker([3]), new()\nr.get(b)\nb.hang = True\nNOW[0] -= 300\ngot = r.get(b)\ncheck("TC-ANGEL-0024", "the computer\'s clock is set back: an answer of unknown age is not used", got[0] is None, got)\nb.go.set()\n\nb, r = Broker([9]), new()\nb.hang = True\nhs = [threading.Thread(target=r.get, args=(b,)) for _ in range(20)]\n[h.start() for h in hs]\n[h.join(5) for h in hs]\ncheck("TC-ANGEL-0012", "twenty pages at the same moment: one read", b.asked == 1 and not any(h.is_alive() for h in hs), b.asked)\nb.go.set()\n\nprint("the two routes")\nimport app.api.acc2_routes as FUNDS  # noqa: E402\nimport app.api.positions_routes as POS  # noqa: E402\nimport app.config.angel_credentials_store as CRED  # noqa: E402\nimport app.execution.executor_factory as FACT  # noqa: E402\n\nROW = {"tradingsymbol": "NIFTY05JAN2725400PE", "exchange": "NFO", "netqty": "-65", "netprice": "100.0", "ltp": "90.0"}\n\n\nclass Angel:\n    pos, funds = Broker([ROW]), Broker({"net": 10.0, "available_cash": 5000.0, "utilised_debits": 0.0})\n\n    def positions_for_page(self):\n        return self.pos()\n\n    def get_funds(self):\n        try:\n            return self.funds()\n        except Exception:\n            return None                                    # as the real one: it writes why and says None\n\n\nclass Kite:\n    def positions(self):\n        return {"net": []}\n\n    def ltp(self, syms):\n        return {}\n\n\nANGEL, SAID = Angel(), []\nPOS.get_kite = lambda: Kite()\nPOS.write_audit_log = SAID.append\nCRED.load_credentials = FUNDS.load_credentials = lambda: {"client_code": "T1"}\nFACT._get_angel_executor = lambda: ANGEL\nPOS._ANGEL_READ, FUNDS._FUNDS_READ = new(), new()\n\nd = POS.positions_today()\ncheck("TC-ANGEL-0013", "Angel One answers: its row and its result are in today\'s positions, as before",\n      [p["account"] for p in d["open"]] == ["ANGELONE"] and d["totals"]["total"] == 650.0 and d["partial"] is False, d)\ncheck("TC-ANGEL-0014", "and its balance", FUNDS.get_funds() == {"available": 5000.0, "net": 10.0}, FUNDS.get_funds())\nANGEL.pos.hang = ANGEL.funds.hang = True\nd, took = timed(POS.positions_today)\nf, took2 = timed(FUNDS.get_funds)\ncheck("TC-ANGEL-0015", "Angel One hangs: both answer all the same, with what it said last", took < 1 and took2 < 1 and len(d["open"]) == 1 and f["available"] == 5000.0, (took, took2, f))\nNOW[0] += 61\nSAID.clear()\nd, f = POS.positions_today(), FUNDS.get_funds()\ncheck("TC-ANGEL-0016", "after a minute: no Angel One rows, marked as not complete, said in the log; no balance",\n      d["open"] == [] and d["partial"] is True and any("Angel read failed ERR=no answer" in s for s in SAID) and f == {"available": None, "net": None}, (d, f, SAID))\nANGEL.pos.hang = ANGEL.funds.hang = False\nANGEL.pos.go.set()\nANGEL.funds.go.set()\ncheck("TC-ANGEL-0017", "it is back: rows and balance again", until(lambda: len(POS.positions_today()["open"]) == 1 and FUNDS.get_funds()["available"] == 5000.0))\nCRED.load_credentials = FUNDS.load_credentials = lambda: None\nn = ANGEL.pos.asked + ANGEL.funds.asked\nd, f = POS.positions_today(), FUNDS.get_funds()\ncheck("TC-ANGEL-0018", "no Angel One account: not asked, nothing missing", ANGEL.pos.asked + ANGEL.funds.asked == n and d["partial"] is False and f == {"available": None}, (d, f))\n\nprint("after a start: the first login hangs")\nimport app.brokers.angel_manager as AM  # noqa: E402\nimport app.execution.angel_executor as AE  # noqa: E402\nimport importlib  # noqa: E402\n\nimportlib.reload(FACT)                                     # the real factory again\nCREDS = {"client_code": "T1", "api_key": "k", "pin": "0", "totp_secret": "JBSWY3DPEHPK3PXP", "enabled": True}\nCRED.load_credentials = FUNDS.load_credentials = AM.load_credentials = lambda: CREDS\nAM.load_session, AM.save_session = (lambda: None), (lambda *a: None)\nAM.pyotp = type("P", (), {"TOTP": staticmethod(lambda s: type("T", (), {"now": staticmethod(lambda: "000000")}))})   # not on every machine\nLOGINS, GO, UP, NO = [], threading.Event(), [False], []\n\n\nclass Reply:\n    ok, status_code = True, 200\n\n    def __init__(self, body):\n        self.body, self.text = body, ""\n\n    def json(self):\n        return self.body\n\n\ndef login(url, **kw):\n    LOGINS.append(url)\n    GO.wait(10)\n    if not UP[0]:\n        raise OSError("name not found")\n    return Reply({"status": True, "data": {"jwtToken": "x.y.z"}})\n\n\ndef ask(url, **kw):\n    if NO:\n        return Reply({"status": False, "message": "Invalid Token", "errorcode": "AG8001", "data": None})\n    return Reply({"status": True, "data": [ROW] if "getPosition" in url else {"net": "10.0", "availablecash": "5000.0", "utiliseddebits": None}})\n\n\nAM.requests = type("R", (), {"post": staticmethod(login)})\nAE.requests = type("R", (), {"get": staticmethod(ask), "post": staticmethod(login)})\nFUNDS.get_angel_manager = FACT.get_angel_manager\nPOS._ANGEL_READ, FUNDS._FUNDS_READ, FUNDS._STATUS_READ = new(), new(), new()\nUP[0] = True\ntook, got = [], []\n\n\ndef page(f):\n    r, t = timed(f)\n    took.append(t)\n    got.append(r)\n\n\nhs = [threading.Thread(target=page, args=(f,)) for f in (POS.positions_today, FUNDS.get_funds, FUNDS.get_status) * 3]\n[h.start() for h in hs]\n[h.join(5) for h in hs]\ncheck("TC-ANGEL-0025", "nine pages ask while the first login hangs: all have an answer within a second, and there is one login",\n      len(took) == 9 and max(took) < 1 and len(LOGINS) == 1, (took, LOGINS))\nst = [g for g in got if "last_error" in g]\ncheck("TC-ANGEL-0026", "meanwhile: account set up, not connected, with the reason", len(st) == 3 and all(s["configured"] and s["waiting"] and not s["connected"] and "no answer" in s["last_error"] for s in st), st)\nGO.set()\ncheck("TC-ANGEL-0027", "the login ends: connected, balance and rows are there", until(lambda: FUNDS.get_status()["connected"] and not FUNDS.get_status()["waiting"] and FUNDS.get_funds()["available"] == 5000.0\n      and [p["account"] for p in POS.positions_today()["open"]] == ["ANGELONE"] and POS.positions_today()["accounts"]["angelone"]["connected"] is True) and len(LOGINS) == 1, LOGINS)\n\nNO.append(1)\ngot = POS.positions_today(), FUNDS.get_funds()\ncheck("TC-ANGEL-0028", "Angel One refuses the read: that is not an empty account, the last answer stays",\n      [p["account"] for p in got[0]["open"]] == ["ANGELONE"] and got[1]["available"] == 5000.0, got)\nNOW[0] += 61\ngot = POS.positions_today(), FUNDS.get_funds()\ncheck("TC-ANGEL-0029", "a minute of refusals: positions marked as not complete, no balance, never 0 rupees",\n      not got[0]["open"] and got[0]["partial"] is True and got[1]["available"] is None, got)\n\nprint(f"\\n{25 - len(set(BAD))} passed, {len(set(BAD))} failed")\nsys.exit(1 if BAD else 0)\n',
    'frontend/scripts/test_api_poll.mjs':
        '// frontend/scripts/test_api_poll.mjs — ── ANGEL_SLOW_20261229 ── (TD-412, DEF-397)\n// Reads that a page asks again every few seconds (header, today\'s positions) are given up when they hang: a window has six connections\n// to the app, and on 29 Dec 2026 reads that waited for Angel One held all six. The real api.js; only fetch and the clock are stand-ins.\n//   node frontend/scripts/test_api_poll.mjs\nimport { readFileSync } from "node:fs";\nimport { dirname, join } from "node:path";\nimport { fileURLToPath } from "node:url";\nconst SRC = join(dirname(fileURLToPath(import.meta.url)), "..", "src");\nconst say = console.log;\nconsole.log = () => {}; console.error = () => {};\nglobalThis.window = { __SCALP_API_BASE__: "http://test" };\nlet open = 0, asked = [], hang = false;\nglobalThis.fetch = (url, { signal } = {}) => new Promise((ok, no) => {\n  asked.push(url); open += 1;\n  if (!hang) { open -= 1; ok({ ok: true, status: 200, json: async () => ({ url }) }); return; }\n  signal?.addEventListener("abort", () => { open -= 1; no(new Error("aborted")); });\n});\nconst timers = new Map(); let n = 0;\nglobalThis.setTimeout = (f, ms) => { timers.set(++n, { f, ms }); return n; };\nglobalThis.clearTimeout = (id) => { timers.delete(id); };\nconst api = await import(`data:text/javascript;base64,${readFileSync(join(SRC, "api.js")).toString("base64")}`);\nlet pass = 0, fail = 0;\nconst ok = (id, name, yes, got) => { if (yes) { pass++; say(`  PASS  ${id} ${name}`); } else { fail++; say(`  FAIL  ${id} ${name}  [got ${JSON.stringify(got)}]`); } };\n\nconst READS = { getStatus: "/status", getZerodhaStatus: "/zerodha/status", getAccountBalance: "/zerodha/funds", getGuardStatus: "/api/guard/status", getTodayPositions: "/positions/today" };\nfor (const f of Object.keys(READS)) await api[f]();\nok("TC-ANGEL-0019", "the app answers: each read has its answer and leaves no timer behind", asked.join() === Object.values(READS).map((p) => `http://test${p}`).join() && timers.size === 0, [asked, timers.size]);\n\nhang = true;\nconst ends = Object.keys(READS).map((f) => api[f]().then((v) => v, () => "failed"));\nawait Promise.resolve();\nconst held = open, limits = [...timers.values()].map((t) => t.ms);\n[...timers.values()].forEach((t) => t.f());\nconst got = await Promise.all(ends);\nok("TC-ANGEL-0020", "the app does not answer: each read is given up after 8 seconds and its connection is free again", held === 5 && limits.every((ms) => ms === 8000) && limits.length === 5 && open === 0, [held, limits, open]);\nok("TC-ANGEL-0021", "a read that is given up counts as failed (the balance: none), so the page keeps its last answer", got.filter((x) => x === "failed").length === 4 && got[2].net === null, got);\n\nconst app = readFileSync(join(SRC, "App.jsx"), "utf8");\nconst round = app.slice(app.indexOf("const pollHealth"), app.indexOf("setInterval(pollHealth"));\nconst LIMITED = [...Object.keys(READS), "poll"], calls = [...round.slice(round.indexOf("allSettled([") + 12, round.indexOf("]);")).matchAll(/^\\s*(\\w+)\\(/gm)].map((m) => m[1]);\nok("TC-ANGEL-0022", "the header asks a new round only when the last one has ended, and each of its six reads has the limit", /if \\(asking\\.current\\) return;/.test(round) && /finally \\{ asking\\.current = false; \\}/.test(round)\n  && calls.length === 6 && calls.every((c) => LIMITED.includes(c)), calls);\nconst card = readFileSync(join(SRC, "components", "AngelAccountCard.jsx"), "utf8");\nok("TC-ANGEL-0030", "Connections: while the first login goes on, the Angel One card asks again and does not say signed out",\n  /if \\(!status\\?\\.waiting\\) return undefined;\\s*const t = setTimeout\\(refresh, 3000\\);[^}]*\\}, \\[status\\]\\);/.test(card) && /waiting \\? "Not known yet" : configured \\?/.test(card));\nsay(`\\n${pass} passed, ${fail} failed`);\nprocess.exit(fail ? 1 : 0);\n',
}
def copies(rel):
    yield os.path.join(repo, rel)
    for a, b in BUILD.items():
        if rel.startswith(a) and os.path.isdir(os.path.join(repo, b)):
            yield os.path.join(repo, b + rel[len(a):])
def rd(p): return open(p, encoding="utf-8").read()
def wr(p, s): open(p, "w", encoding="utf-8").write(s)
def repo_map():
    for gen, a_ in (("scripts/gen_repo_map.py", []), ("scripts/regression/master_suite.py", ["refresh"])):
        g = os.path.join(repo, gen)
        if os.path.exists(g):
            r = subprocess.run([sys.executable, g] + a_, cwd=repo, capture_output=True, text=True)
            if r.returncode: print(f"  !! {gen} {' '.join(a_)} failed - pre-commit will refresh it")
def applied(cur, rel): return all(nw in cur for _, nw in EDITS[rel])
if "--rollback" in args:
    n = 0
    for rel in EDITS:
        for p in copies(rel):
            if not os.path.exists(p): continue
            cur, bak = rd(p), p + ".bak-" + FENCE
            if not applied(cur, rel):
                if os.path.exists(bak): print("  not applied here, backup left:", os.path.relpath(bak, repo))
                continue
            back = cur                     # take out exactly what was put in: a later edit elsewhere in the file stays
            for old, nw in reversed(EDITS[rel]): back = back.replace(nw, old)
            wr(p, back); n += 1
            if os.path.exists(bak): os.remove(bak)
    for rel, body in NEW.items():
        for p in copies(rel):
            if not os.path.exists(p): continue
            if rd(p) != body: print("  changed since apply, left as is:", os.path.relpath(p, repo)); continue
            os.remove(p); n += 1
            d = os.path.dirname(p)
            if os.path.isdir(os.path.join(d, "__pycache__")) and not [x for x in os.listdir(d) if x != "__pycache__"]:
                shutil.rmtree(os.path.join(d, "__pycache__"), ignore_errors=True)
            if os.path.isdir(d) and not os.listdir(d): os.rmdir(d)
    repo_map(); print(f"rolled back {n} file(s)"); sys.exit(0)
for _pf, _fence in PARENTS.items():
    if not os.path.exists(os.path.join(repo, _pf)): die(f"{_pf} missing")
    if _fence not in rd(os.path.join(repo, _pf)): die(f"parent fence {_fence} missing in {_pf}")
plan = []
for rel in EDITS:
    for p in copies(rel):
        if not os.path.exists(p): die(f"{os.path.relpath(p, repo)} missing")
        cur = rd(p)
        if applied(cur, rel): print("  already applied:", os.path.relpath(p, repo)); continue
        if FENCE in cur: die(f"{os.path.relpath(p, repo)} carries {FENCE} but not this change: half applied or edited; --rollback first")
        new = cur
        for old, nw in EDITS[rel]:
            if new.count(old) != 1: die(f"{os.path.relpath(p, repo)}: expected 1 match, found {new.count(old)}: {old[:80]!r}")
            new = new.replace(old, nw)
        plan.append((p, cur, new))
for rel, body in NEW.items():
    for p in copies(rel):
        if os.path.exists(p) and rd(p) == body: print("  already applied:", os.path.relpath(p, repo)); continue
        if os.path.exists(p): die(f"{os.path.relpath(p, repo)} exists with other content")
        plan.append((p, None, body))
if not plan: print("ok already applied"); sys.exit(0)
st = subprocess.run(["git", "status", "--porcelain", "--"] + [os.path.relpath(p, repo) for p, _, _ in plan], cwd=repo, capture_output=True, text=True).stdout
if st.strip() and "--force" not in args: die("uncommitted changes on a target:\n" + st)
def _term(*_): raise KeyboardInterrupt   # a kill (SIGTERM) restores like Ctrl-C
signal.signal(signal.SIGTERM, _term)
done, made = [], []
def undo():
    for p, cur in reversed(done):
        if cur is None:
            if os.path.exists(p): os.remove(p)
        else:
            wr(p, cur)
            if os.path.exists(p + ".bak-" + FENCE): os.remove(p + ".bak-" + FENCE)
    for d in reversed(made):
        shutil.rmtree(os.path.join(d, "__pycache__"), ignore_errors=True)
        if os.path.isdir(d) and not os.listdir(d): os.rmdir(d)
    repo_map()
try:
    for p, cur, new in plan:
        d = os.path.dirname(p)
        if not os.path.isdir(d): os.makedirs(d); made.append(d)
        if cur is not None: wr(p + ".bak-" + FENCE, cur)
        done.append((p, cur)); wr(p, new)
        print("  " + ("wrote" if cur is None else "patched"), os.path.relpath(p, repo))
except BaseException as e:
    undo(); die(f"write failed {e!r} - restored")
repo_map()
if "--skip-tests" not in args:
    rs = os.path.join(repo, "scripts", "run_suites.py")   # every suite gets a throw-away HOME (DEF-094, DEF-113)
    home = tempfile.mkdtemp(prefix="apply_home_")
    env = dict(os.environ, HOME=home, TMPDIR=home)
    if not all(os.path.isdir(os.path.join(repo, "frontend", "node_modules", m)) for m in ("esbuild", "jsdom")):
        print("  not run here (the web packages are not installed): " + ", ".join(NEED_NPM))
        TESTS = [t for t in TESTS if t not in NEED_NPM]
    try:
        r = subprocess.run([sys.executable, rs] + TESTS, cwd=repo, env=env, capture_output=True, text=True)
    except BaseException:   # Ctrl-C or a kill mid-test: never leave the change applied but untested
        undo(); shutil.rmtree(home, ignore_errors=True); die("interrupted during the tests - restored")
    shutil.rmtree(home, ignore_errors=True)
    print("  " + ((r.stdout.strip().splitlines() or [""])[-1] or r.stderr.strip()[-300:]))
    if r.returncode or "No such file" in r.stdout:
        print(r.stdout[-3000:])
        undo(); die("suites failed - restored")
print(f"ok {FENCE} applied: Angel One cannot hold up the pages. Commit the changed files and this script.")
