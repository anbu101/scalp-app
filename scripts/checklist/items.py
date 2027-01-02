# scripts/checklist/items.py — ── RELIABILITY_GATE_20261118 ── (TD-048)
#                              ── ISOLATED_HOME_20261122 ── CL-15 (DEF-094)
#                              ── VET_MODE_FOLLOW_20261125 ── CL-16 (DEF-102)
#                              ── HOOK_NO_ADD_20261126 ── CL-17 (DEF-060)
#                              ── PYTEST_FALLBACK_20261126 ── CL-18 (DEF-098; ported from e7ea184f, where it was CL-16)
#                              ── FLEET_MONITOR_FIX_20261127 ── CL-19 (DEF-109)
#                              ── MONITOR_DEPLOY_FILES_20261127 ── CL-20 (DEF-110)
#                              ── RELEASE_STAMP_GUARD_20261127 ── CL-21 (DEF-112)
#                              ── TEST_HOME_GUARD_20261127 ── CL-22 (DEF-113)
#                              ── TRACK_BT_TOOLS_20261206 ── CL-23 (DEF-135)
#                              ── VPS_LINUX_SIGN_20261208 ── CL-24 (DEF-140)
#                              ── DEPLOY_TAG_GUARD_20261216 ── CL-25 (DEF-185)
#                              ── SUPPORT_TABLES_GUARD_20261216 ── CL-26 (DEF-186)
#                              ── OPEN_GUARD_20261217 ── CL-27 (DEF-194…DEF-206)
#                              ── EXEC_PUBLIC_ONLY_20261217 ── CL-28 (DEF-207)
#                              ── FLEET_BOOK_GUARD_20261218 ── CL-29 (DEF-222)
#                              ── VET_TMP_TESTS_20261226 ── CL-30 (DEF-303)
#                              ── OFF_REST_20261228 ── CL-31 (DEF-391)
#                              ── OWN_STOP_20270102 ── CL-32 (DEF-468)
#                              ── TWICE_NAMED_20270102 ── CL-33 (TD-459, DEF-498)
#
# The reliability checklist. Each item has
#   trigger  — something you can read from the staged diff (paths + added lines)
#   check    — an automatic check ("auto": findings block in enforce mode), or a
#              question a person answers ("ack": needs "Ack: CL-NN <why>")
#   incidents — the defects / scars behind it, so nobody has to guess why it exists
#
# The gate (scripts/hooks/reliability_checklist.py) loads THIS FILE FROM HEAD,
# never from the commit being checked: a change cannot loosen its own checks.
# An edit here takes effect from the next commit.
#
# Stdlib only. A check gets `ctx` (see Ctx in the gate) and returns
# (triggered: bool, findings: list[str], note: str).
import ast
import re

STRATEGY_DIRS = {"bb_options", "bb_v2", "brk", "emc", "ha_options", "ic", "orb", "pst",   # STRAT_PRUNE_20261216: gc, lvb, tvx gone
                 "scalp_v3", "scalpv5", "tma", "tma2", "tsg", "vet"}
ENGINE_TO_BACKTEST = {"brk": "brk", "emc": "emc", "ic": "ic", "orb": "orb", "pst": "pst",
                      "scalpv5": "scalpv5", "tma": "tma", "tma2": "tma", "tsg": "tsg", "vet": "vet",
                      "ha_options": "ha", "bb_options": "bb"}
FLEET_DIRS = ("backend/app/engine/ic/", "backend/app/engine/tma2/", "backend/app/engine/tma/",
              "backend/app/engine/tsg/", "backend/app/engine/vet/", "backend/app/execution/")
FLEET_FILES = ("backend/app/engine/broker_reconciliation.py", "backend/app/engine/exit_boot.py",
               "backend/app/engine/exit_reconciliation.py", "backend/app/engine/trade_store.py",
               "backend/app/engine/order_state_store.py", "backend/app/engine/startup_reconciliation.py")
FLEET_SUITES = ["backend/app/engine/test_fleet_live.py", "backend/app/engine/test_fleet_adversarial.py",
                "backend/app/engine/test_safety_layers.py"]
EXEC_SUITES = ["backend/app/execution/test_broker_truth.py"]


def is_test(p):
    b = p.rsplit("/", 1)[-1]
    return (b.startswith("test_") or "/tests/" in p or "/uitest/" in p or "testkit" in b
            or b.endswith((".test.js", ".test.jsx")))


def backend_py(p):
    return p.startswith("backend/app/") and p.endswith(".py") and not is_test(p)


def added(ctx, pred, rx):
    """(path, line_no, text) for added lines of files matching pred whose text matches rx."""
    rx = re.compile(rx) if isinstance(rx, str) else rx
    out = []
    for f in ctx.files:
        if f.status == "D" or not pred(f.path):
            continue
        for n, t in f.added:
            s = t.strip()
            if s.startswith(("#", "//", "*")):
                continue
            if rx.search(t):
                out.append((f.path, n, s[:120]))
    return out


def hits_note(hits, k=3):
    return "; ".join(f"{p}:{n}" for p, n, _ in hits[:k]) + (f" (+{len(hits) - k} more)" if len(hits) > k else "")


# ── CL-01 secrets ─────────────────────────────────────────────────────
SECRET = re.compile(r"""(?i)\b(api_?key|api_?secret|secret(_key)?|access_?token|bot_?token|password|passwd)\b['"]?\s*[:=]\s*[rbu]?['"]([A-Za-z0-9]{16,}|\d{6,}:[A-Za-z0-9_\-]{30,})['"]""")


# ── GATE_FIXTURE_EXEMPT_20261128 ── the gate's own suite feeds sample lines that MUST trip
# CL-01 / CL-10 (a fake API key, a 0.2 s bound); checked there, they are no finding (TD-049).
GATE_FIXTURES = ("scripts/test_reliability_checklist.py",)


def cl01(ctx):
    hits = []
    for p, n, s in added(ctx, lambda p: not p.endswith((".lock", ".svg", ".min.js")) and p not in GATE_FIXTURES,
                         SECRET):
        v = SECRET.search(s).group(3)
        if re.search(r"(?i)x{4,}|your_|example|dummy|placeholder|changeme|<", v):
            continue
        hits.append((p, n, s))
    return bool(hits), [f"{p}:{n} looks like a hard-coded credential — read it from settings / env" for p, n, _ in hits], ""


# ── CL-02 broker truth ────────────────────────────────────────────────
BROKER_READ = re.compile(r"\.positions\(\)|\bget_gtts\(|\bget_open_positions\(|\.gtts\(\)")
BT_EXEMPT = ("backend/app/execution/broker_truth.py", "backend/app/brokers/")


def cl02(ctx):
    hits = added(ctx, lambda p: backend_py(p) and not p.startswith(BT_EXEMPT) and not p.endswith("_executor.py"),
                 BROKER_READ)
    return bool(hits), [f"{p}:{n} reads the broker directly — use broker_truth.read_positions() / read_gtts() "
                        f"(None = unreadable, never [])" for p, n, _ in hits], ""


# ── CL-03 buildConfig deps (stale closure) ────────────────────────────
STATE_DECL = re.compile(r"const\s*\[\s*(\w+)\s*,\s*set\w+\s*\]\s*=\s*(?:React\.)?useState")


def _callbacks(src, name_rx):
    for m in re.finditer(r"const\s+(" + name_rx + r")\s*=\s*useCallback\(", src):
        i, depth, j = m.end(), 1, m.end()
        while depth and j < len(src):
            c = src[j]
            if c in "([{":
                depth += 1
            elif c in ")]}":
                depth -= 1
            j += 1
        call = src[i:j - 1]
        k = call.rfind("[")
        yield m.group(1), src[:m.start()].count("\n") + 1, call[:k], set(re.findall(r"\w+", call[k:]))


def cl03(ctx):
    found, trig = [], False
    for f in ctx.files:
        if f.status == "D" or not f.path.startswith("frontend/src/") or not f.path.endswith((".jsx", ".js")):
            continue
        new_states = {m.group(1) for _, t in f.added for m in [STATE_DECL.search(t)] if m}
        if not new_states:
            continue
        src = f.new_text()
        if "buildConfig" not in src:
            continue
        trig = True
        for name, ln, body, deps in _callbacks(src, r"buildConfig\w*"):
            for s in sorted(new_states):
                if re.search(r"(?<![\w.])" + s + r"\b", body) and s not in deps:
                    found.append(f"{f.path}:{ln} {name} reads new state '{s}' but it is not in the dep array")
    return trig, found, ""


# ── CL-04 boot isolation ──────────────────────────────────────────────
BOOT_OK = {"include_router", "add_middleware", "mount", "on_event", "add_event_handler", "basicConfig",
           "load_dotenv", "getLogger", "setLevel", "addHandler", "filterwarnings", "exception_handler",
           "print", "debug", "info", "warning", "error", "exception", "critical", "append", "setdefault", "start"}
BOOT_FILES = ("backend/app/api_server.py",)


def _top_calls(src):
    try:
        tree = ast.parse(src)
    except SyntaxError:
        return {}
    out = {}

    def walk(body):
        for s in body:
            if isinstance(s, (ast.Try, ast.If)):
                walk(s.body)
                walk(getattr(s, "orelse", []))
                for h in getattr(s, "handlers", []):
                    walk(h.body)
                continue
            v = s.value if isinstance(s, (ast.Expr, ast.Assign, ast.AnnAssign)) else None
            if not isinstance(v, ast.Call):
                continue
            fn = v.func
            nm = fn.attr if isinstance(fn, ast.Attribute) else getattr(fn, "id", "")
            if nm in BOOT_OK or nm[:1].isupper():   # constructors (APIRouter(), FastAPI()) are cheap
                continue
            out.setdefault(ast.unparse(s), s.lineno)
    walk(tree.body)
    return out


def cl04(ctx):
    fs = [f for f in ctx.files if f.path in BOOT_FILES and f.status != "D"]
    if not fs:
        return False, [], ""
    out = []
    for f in fs:
        old, new = _top_calls(f.old_text()), _top_calls(f.new_text())
        for code, ln in new.items():
            if code not in old:
                out.append(f"{f.path}:{ln} new import-time call `{code[:70]}` — heavy startup goes in "
                           f"_run_heavy_startup() under _boot_guard")
    return True, out, ""


# ── CL-05 scheduler ───────────────────────────────────────────────────
def cl05(ctx):
    hits = added(ctx, lambda p: backend_py(p) and p != "backend/app/api_server.py",
                 r"\b(Background|AsyncIO|Blocking)Scheduler\(")
    return bool(hits), [f"{p}:{n} new APScheduler — register jobs on the app scheduler "
                        f"(misfire_grace_time 3600, coalesce) instead" for p, n, _ in hits], ""


# ── CL-06 false CRITICAL (ack) ────────────────────────────────────────
def cl06(ctx):
    hits = [h for h in added(ctx, lambda p: backend_py(p) and not p.endswith("telegram_api.py"),
                             r"\bnotify_critical\(") if not h[2].startswith("def ")]
    return bool(hits), [], hits_note(hits)


# ── CL-07 shared-strike fleet suites ──────────────────────────────────
def cl07(ctx):
    fs = [f.path for f in ctx.files
          if f.path.endswith(".py") and not is_test(f.path) and (f.path.startswith(FLEET_DIRS) or f.path in FLEET_FILES)]
    if not fs:
        return False, [], ""
    suites = FLEET_SUITES + (EXEC_SUITES if any(p.startswith("backend/app/execution/") for p in fs) else [])
    res = ctx.run_suites(suites)
    if res is None:
        return True, [], "SKIPPED: suites not runnable with this Python"
    return True, [f"suite failed: {s}" for s in res], f"{len(suites)} suites"


# ── CL-08 real clock (ack) ────────────────────────────────────────────
CLOCK = re.compile(r"\b\w*(_ts|_epoch|epoch|_ms|minute_of_day)\b\s*(<=|>=|<|>)(?!>)|(?<![<>-])(<=|>=|<|>)\s*\w*(_ts|_epoch|epoch|_ms|minute_of_day)\b")


LIVE_DIRS = tuple("backend/app/" + d + "/" for d in ("engine", "execution", "jobs", "recon", "risk", "utils",
                                                      "marketdata", "db", "trading", "services"))


def live_py(p):
    return backend_py(p) and p.startswith(LIVE_DIRS)


def cl08(ctx):
    hits = added(ctx, live_py, CLOCK)
    return bool(hits), [], hits_note(hits)


# ── CL-09 UI layout (ack; a uitest change in the same commit counts) ──
LAYOUT = re.compile(r"\b(width|height|maxWidth|minWidth|maxHeight|minHeight|max-width|min-width|max-height|"
                    r"min-height|gridTemplate\w*|grid-template\w*|flexBasis|flex-basis|position)\s*[:=]\s*"
                    r"['\"`{]?\s*(\d|calc|min\(|max\(|clamp|repeat|absolute|fixed|sticky)")


def cl09(ctx):
    hits = added(ctx, lambda p: p.startswith("frontend/src/") and p.endswith((".jsx", ".js", ".css")) and not is_test(p),
                 LAYOUT)
    if not hits:
        return False, [], ""
    if any(f.path.startswith("frontend/uitest/") for f in ctx.files):
        return True, [], "ACKED-BY: frontend/uitest changed in this commit"
    return True, [], hits_note(hits)


# ── CL-10 test timing ─────────────────────────────────────────────────
TIMING = re.compile(r"(?i)\b\w*(elapsed|took|duration|latency|secs|seconds|_dt|_s)\b\s*<=?\s*0\.\d")


def cl10(ctx):
    hits = added(ctx, lambda p: is_test(p) and p not in GATE_FIXTURES, TIMING)
    return bool(hits), [f"{p}:{n} timing bound under 1 s — slower Macs miss it (DEF-037: 0.21 s vs 0.2 s); "
                        f"use ≥ 1 s or a relative check" for p, n, _ in hits], ""


# ── CL-11 apply script shape ──────────────────────────────────────────
def cl11(ctx):
    fs = [f for f in ctx.files if f.status != "D" and "/" not in f.path and re.match(r"apply_\w+\.py$", f.path)]
    if not fs:
        return False, [], ""
    need = [(r"\b[A-Z][A-Z0-9_]+_20\d{6}\b", "a dated FENCE"),
            (r"\.bak-|--rollback", "a way back (.bak-<FENCE> backups or --rollback)")]
    out = []
    for f in fs:
        src = f.new_text()
        for rx, what in need:
            if not re.search(rx, src):
                out.append(f"{f.path}: no {what}")
    return True, out, ""


# ── CL-12 close booking (ack) ─────────────────────────────────────────
def cl12(ctx):
    hits = [h for h in added(ctx, live_py, r"\bclose_trade\(|\bexit_order_id\b|['\"]CLOSED['\"]|\bBROKER_EXIT\b")
            if not h[2].startswith("def ")]
    return bool(hits), [], hits_note(hits)


# ── CL-13 live changed, backtest not (ack) ────────────────────────────
LOGIC = re.compile(r"(?i)\b(entry|exit|stop|sl|tp|target|signal|cross\w*|threshold|premium|strike|lots?)\b\s*(=|<|>|\*|\+|-|/)")


def cl13(ctx):
    paths = {f.path for f in ctx.files}
    logic = {f.path for f in ctx.files if any(LOGIC.search(t) for _, t in f.added)}
    miss = []
    for p in sorted(logic):
        m = re.match(r"backend/app/engine/(\w+)/", p)
        if not m or is_test(p) or not p.endswith(".py") or m.group(1) not in ENGINE_TO_BACKTEST:
            continue
        bt = "backend/app/backtest/" + ENGINE_TO_BACKTEST[m.group(1)] + "/"
        if not any(q.startswith(bt) for q in paths):
            miss.append(f"{m.group(1)} (no change under {bt})")
    miss = sorted(set(miss))
    return bool(miss), [], "; ".join(miss)


# ── CL-14 strategy independence (ack) ─────────────────────────────────
def cl14(ctx):
    hits = []
    for f in ctx.files:
        m = re.match(r"backend/app/engine/(\w+)/", f.path)
        if f.status == "D" or not m or is_test(f.path) or not f.path.endswith(".py"):
            continue
        for n, t in f.added:
            im = re.match(r"\s*(?:from|import)\s+(?:backend\.)?(?:app\.)?engine\.(\w+)", t)
            if im and im.group(1) in STRATEGY_DIRS and im.group(1) != m.group(1):
                hits.append((f.path, n, f"{m.group(1)} → {im.group(1)}"))
    return bool(hits), [], "; ".join(f"{p}:{n} {s}" for p, n, s in hits[:3])


# ── CL-15 suite runners give every suite a throw-away HOME ────────────
RUNNERS = ("scripts/run_suites.py", "scripts/regression/master_suite.py", "scripts/mutation/mutmut_run.py",
           "scripts/ci/run_ci_suites.py")
HOME_SET = re.compile(r"""\bHOME\s*=\s*(?!os\.path\.expanduser)\S|\[\s*["']HOME["']\s*\]\s*=|\bisolate_home\(|"""
                      r"""\bplan\([^)]*\bhome\s*=""")


def cl15(ctx):
    fs = [f for f in ctx.files if f.status != "D" and f.path in RUNNERS]
    if not fs:
        return False, [], ""
    return True, [f"{f.path}: runs suites without pointing HOME at a throw-away folder — a suite then saves into "
                  f"the real ~/.scalp-app (DEF-094)" for f in fs if not HOME_SET.search(f.new_text())], ""


# ── CL-16 a Settings mode change needs no restart (DEF-102) ───────────
EXEC_OR_MODE = re.compile(r"get_executor_for_strategy\(|trade_execution_mode")
MODE_TEST = re.compile(r"LIVE|\bmode\b", re.I)


def live_only_executor(src):
    """Lines of get_executor_for_strategy( calls in the BODY of an
    `if <mode / LIVE test>:` when the file builds it nowhere else — the
    executor then exists only if the mode was LIVE at arm (DEF-102)."""
    tree = ast.parse(src)
    parent = {c: n for n in ast.walk(tree) for c in ast.iter_child_nodes(n)}
    gated, free = [], []
    for n in ast.walk(tree):
        if not (isinstance(n, ast.Call)
                and getattr(n.func, "id", getattr(n.func, "attr", "")) == "get_executor_for_strategy"):
            continue
        child, p, in_live = n, parent.get(n), False
        while p is not None:
            if isinstance(p, ast.If) and MODE_TEST.search(ast.get_source_segment(src, p.test) or ""):
                in_live = any(child is b for b in p.body)
                break
            child, p = p, parent.get(p)
        (gated if in_live else free).append(n.lineno)
    return gated if (gated and not free) else []


def cl16(ctx):
    fs = [f for f in ctx.files
          if f.status != "D" and f.path.startswith("backend/app/engine/") and f.path.endswith(".py")
          and not is_test(f.path) and any(EXEC_OR_MODE.search(t) for _, t in f.added)]
    if not fs:
        return False, [], ""
    out = []
    for f in fs:
        try:
            hits = live_only_executor(f.new_text())
        except SyntaxError:
            continue
        if hits:
            out.append(f"{f.path}:{hits}: the broker executor is built only when the arm-time mode is LIVE — "
                       f"a PAPER→LIVE switch in Settings then needs a restart (DEF-102). Pre-build it whatever "
                       f"the mode and read the mode at entry.")
    return True, out, f"{len(fs)} engine file(s) scanned"



# ── CL-17 a pre-commit hook never stages files (DEF-060) ──────────────
GIT_ADD = re.compile(r"""["']git["']\s*,\s*["'](add|stage)["']""")      # subprocess.run(["git", "add", …])


def cl17(ctx):
    fs = [f for f in ctx.files if f.status != "D" and f.path.startswith("scripts/hooks/") and f.path.endswith(".py")]
    if not fs:
        return False, [], ""
    out = []
    for f in fs:
        for n, t in enumerate(f.new_text().splitlines(), 1):
            if GIT_ADD.search(t) and not t.strip().startswith("#"):
                out.append(f"{f.path}:{n}: a pre-commit hook runs `git add` — when the file also has unstaged edits, "
                           f"pre-commit cannot restore its stash and those edits are left only in ~/.cache/pre-commit "
                           f"(DEF-060). Rewrite the file, exit 1, and say 'git add it and commit again'.")
                break
    return True, out, f"{len(fs)} hook file(s) scanned"


# ── CL-18 a runner's missing-package check knows python -m's bare message ──
QUOTED_GAP = "No module named '"                 # ModuleNotFoundError: No module named 'x'
BARE_GAP = ": No module named ("                 # <python>: No module named pytest  (python -m, no pytest)


def cl18(ctx):
    fs = [f for f in ctx.files if f.status != "D" and f.path in RUNNERS and "No module named" in f.new_text()]
    if not fs:
        return False, [], ""
    return True, [f"{f.path}: looks for \"No module named 'x'\" only — python -m pytest with no pytest prints "
                  f"\"<python>: No module named pytest\" (no quotes), so every pytest suite counts as FAILED, "
                  f"not 'not runnable here' (DEF-098)"
                  for f in fs if QUOTED_GAP in f.new_text() and BARE_GAP not in f.new_text()], ""



# ── CL-19 crontab edits that survive set -e ── FLEET_MONITOR_FIX_20261127 ── (DEF-109)
CRON_READ = re.compile(r"crontab\s+-l\b")


def cl19(ctx):
    hits = added(ctx, lambda p: not is_test(p), CRON_READ)
    if not hits:
        return False, [], ""
    bad = [(p, n, t) for p, n, t in hits if "grep" in t and "|| true" not in t]
    return True, [f"{p}:{n}: `crontab -l | grep …` with no `|| true` — under set -e an empty crontab "
                  f"(crontab -l exits 1, grep -v finds nothing and exits 1) stops the subshell before the new "
                  f"line is echoed, and `| crontab -` installs an EMPTY crontab (DEF-109). Write "
                  f"`{{ {{ crontab -l 2>/dev/null || true; }} | {{ grep -v X || true; }}; echo …; }} | crontab -`."
                  for p, n, t in bad], f"{len(hits)} crontab read(s) checked"


# ── CL-20 a new server module ships with its deploy ── MONITOR_DEPLOY_FILES_20261127 ── (DEF-110)
DEPLOYS = {"license_server/": "license_server/deploy-license-server.command",
           "monitor_server/": "monitor_server/deploy-monitor.command"}


def _deploy_text(ctx, path):
    for f in ctx.files:
        if f.path == path and f.status != "D":
            return f.new_text()
    try:
        return open(path, encoding="utf-8").read()
    except OSError:
        return ""


def cl20(ctx):
    new = [f.path for f in ctx.files if f.status == "A" and f.path.endswith(".py") and not is_test(f.path)
           and f.path.count("/") == 1 and f.path.split("/")[0] + "/" in DEPLOYS]
    if not new:
        return False, [], ""
    out = []
    for p in new:
        dep = DEPLOYS[p.split("/")[0] + "/"]
        txt = _deploy_text(ctx, dep)
        name = p.split("/")[1]
        if re.search(r"(^|[\s\"'])" + re.escape(name) + r"([\s\"';]|$)", txt, re.M):
            continue
        if "ls *.py" in txt:
            continue
        out.append(f"{p}: not in {dep}'s file list — the deploy will not copy it and the service dies on "
                   f"import (DEF-110). Add it to the list (or `Ack: CL-20 <why>` for a local-only tool).")
    return True, out, f"{len(new)} new server module(s) checked"


# ── CL-21 a release bump stamps the backend too ── RELEASE_STAMP_GUARD_20261127 ── (DEF-112)
TAURI_CONF = "desktop/src-tauri/tauri.conf.json"
STAMP = "backend/app/version_stamp.txt"
VER_LINE = re.compile(r'^\s*"version"\s*:\s*"(\d+\.\d+\.\d+)"')


def cl21(ctx):
    conf = next((f for f in ctx.files if f.path == TAURI_CONF and f.status != "D"), None)
    if conf is None:
        return False, [], ""
    new_v = next((m.group(1) for _, t in conf.added for m in [VER_LINE.match(t)] if m), None)
    if not new_v:
        return False, [], ""
    stamp = next((f for f in ctx.files if f.path == STAMP and f.status != "D"), None)
    got = (stamp.new_text().strip() if stamp else "")
    if got == new_v:
        return True, [], f"version {new_v} stamped"
    return True, [f"{TAURI_CONF} bumps the version to {new_v} but {STAMP} "
                  f"{'says ' + repr(got) if stamp else 'is not in this commit'} — the backend would report the old "
                  f"version and every install would show a false update banner (DEF-112). Release with the repo-root "
                  f"./deploy-scalp.command, which writes both."], ""

# ── CL-22 apply scripts run their tests with a throw-away HOME (DEF-113) ──
RUNS_TESTS = re.compile(r"""subprocess\.(?:run|call|check_call|check_output|Popen)\(""")


def cl22(ctx):
    fs = [f for f in ctx.files if f.status != "D" and "/" not in f.path and re.match(r"apply_\w+\.py$", f.path)]
    fs = [f for f in fs if RUNS_TESTS.search(f.new_text()) and re.search(r"\btest_\w+\.py|\bTESTS\b", f.new_text())]
    if not fs:
        return False, [], ""
    return True, [f"{f.path}: runs tests without pointing HOME at a throw-away folder — a suite then writes its "
                  f"fake Zerodha key / Telegram config into the real ~/.scalp-app (DEF-113)"
                  for f in fs if not HOME_SET.search(f.new_text())], ""

# ── CL-23 an imported app.* module is in git ── TRACK_BT_TOOLS_20261206 ── (DEF-135)
APP_IMPORT = re.compile(r"^\s*(?:from\s+(app(?:\.\w+)*)\s+import\s+(.+)|import\s+(app(?:\.\w+)*))")


def _git_tracked(path):
    import subprocess
    r = subprocess.run(["git", "ls-files", "--error-unmatch", "--", path], capture_output=True, text=True)
    return r.returncode == 0


def cl23(ctx):
    import os
    hits = added(ctx, lambda p: p.startswith("backend/app/") and p.endswith(".py"), APP_IMPORT)
    if not hits:
        return False, [], ""
    in_change = {f.path for f in ctx.files if f.status != "D"}
    out, seen = [], set()
    for p, n, s in hits:
        m = APP_IMPORT.match(s)
        mod = m.group(1) or m.group(3)
        mods = [mod]
        if m.group(1):
            names = m.group(2).strip().strip("()").split(",")
            mods += [mod + "." + x.split(" as ")[0].strip() for x in names if re.fullmatch(r"\w+", x.split(" as ")[0].strip())]
        for md in mods:
            base = "backend/" + md.replace(".", "/")
            for f in (base + ".py", base + "/__init__.py"):
                if (p, f) in seen or not os.path.isfile(f):
                    continue
                seen.add((p, f))
                if f in in_change or _git_tracked(f):
                    continue
                out.append(f"{p}:{n}: imports {md}, but {f} is on disk and NOT in git (untracked or .gitignored) — "
                           f"it works here and is missing from every CI release, which builds from git (DEF-135). "
                           f"git add it (narrow the ignore rule: `git check-ignore -v {f}`).")
    return True, out, f"{len(hits)} app.* import line(s) checked"

# ── CL-24 a CI tool fetched with npx is pinned (DEF-140) ──────────────
NPX = re.compile(r"\bnpx\b(.*)")
NPX_PINNED = re.compile(r"^(@[\w.-]+/)?[\w.-]+@\d+\.\d+\.\d+$")
ENV_DROPPED = "-u TAURI_SIGNING_PRIVATE_KEY"


def workflow(p):
    return p.startswith(".github/workflows/") and p.endswith((".yml", ".yaml"))


def cl24(ctx):
    hits = added(ctx, workflow, NPX)
    if not hits:
        return False, [], ""
    lines = {(f.path, n): t for f in ctx.files if workflow(f.path) for n, t in f.added}
    out = []
    for p, n, _ in hits:
        t = lines[(p, n)]
        args = [a for a in NPX.search(t).group(1).split() if not a.startswith("-")]
        pkg = args[0] if args else ""
        if not NPX_PINNED.match(pkg):
            out.append(f"{p}:{n} npx runs '{pkg or '?'}' without an exact version (pkg@x.y.z): CI gets whatever "
                       f"was published last (DEF-140: @tauri-apps/cli@2 became 2.13 and refused the release key)")
        if "signer sign" in t and ENV_DROPPED not in t and ENV_DROPPED not in lines.get((p, n - 1), ""):
            out.append(f"{p}:{n} `tauri signer sign` with a key file: drop the TAURI_SIGNING_* env for the call "
                       f"(env -u TAURI_SIGNING_PRIVATE_KEY -u TAURI_SIGNING_PRIVATE_KEY_PASSWORD …)")
    return True, out, f"{len(hits)} npx line(s) checked"


# ── CL-25 a release script deletes a tag only after proving its build failed ── DEPLOY_TAG_GUARD_20261216 ── (DEF-185)
TAG_DELETE = re.compile(r"""\bgit\s+push\b[^#\n]*(?:\s--delete\s+(?:\S+\s+)?["']?(?:refs/tags/|\$\{?\w*TAG|v\d)"""
                        r"""|\s["']?:refs/tags/)|\bgh\s+release\s+delete\b""")
RUN_CHECK = re.compile(r"\bgh\s+run\s+list\b")


def shell_script(p):
    return p.endswith((".command", ".sh"))


def cl25(ctx):
    hits = added(ctx, shell_script, TAG_DELETE)
    if not hits:
        return False, [], ""
    out = []
    for p, n, _ in hits:
        f = next(f for f in ctx.files if f.path == p)
        lines = f.new_text().splitlines()
        first = next((i for i, t in enumerate(lines, 1) if RUN_CHECK.search(t) and not t.strip().startswith("#")), None)
        if first is None or first > n:
            out.append(f"{p}:{n} deletes a remote tag / GitHub release with no `gh run list` check of the tag's "
                       f"build before it: a tag whose build is queued, running or succeeded is someone's live "
                       f"release (DEF-185: a piped 'y' deleted another session's v12.0.78 mid-build). Delete only "
                       f"a failed / cancelled build of HEAD, and confirm with the tag's name, not y/N.")
    return True, out, f"{len(hits)} tag / release delete line(s) checked"


# ── CL-26 the portal's Settings tables follow the app's Settings page ── SUPPORT_TABLES_GUARD_20261216 ── (DEF-186)
SUPPORT_GENERATORS = ("scripts/gen_support_labels.py", "scripts/gen_support_schema.py")
# ── UI_ONE_LOOK_20261225 ── (TD-360) the names in these tables come from displayNames.js
SUPPORT_TRIGGERS = ("frontend/src/pages/Settings.jsx", "frontend/src/strategies/displayNames.js", "monitor_server/support_labels.py",
                    "monitor_server/support_schema.py") + SUPPORT_GENERATORS


def cl26(ctx):
    import os
    import subprocess
    import sys
    if not any(f.path in SUPPORT_TRIGGERS for f in ctx.files):
        return False, [], ""
    out, ran = [], 0
    for g in SUPPORT_GENERATORS:
        if not os.path.isfile(g):
            continue
        ran += 1
        try:
            r = subprocess.run([sys.executable, g, "--check"], capture_output=True, text=True, timeout=120)
        except Exception as e:
            out.append(f"{g} --check could not run: {e!r}"[:300])
            continue
        if r.returncode != 0:
            why = ((r.stdout + r.stderr).strip().splitlines() or ["stale"])[-1][:200]
            out.append(f"{why} — the Fleet Monitor's Settings tab draws the app's Settings page from this table; "
                       f"run python3 {g} and commit the table with the Settings change (DEF-186: Tigris 2 Ed 1.1's "
                       f"new field and helper texts never reached the portal)")
    return True, out, f"{ran} support table(s) checked"

# ── CL-27 an opening order asks the account-wide guard (DEF-194…DEF-206) ──
# ── OPEN_GUARD_20261217 ── Zerodha nets one contract across every book on the
# account: a BUY on a contract another book (or the same strategy) is SHORT
# closes that short at the broker while both books keep their legs; a SELL on
# one held long does the same to the long. The quantity check cannot see it.
OPEN_ORDER = re.compile(r"\.place_(?:buy|wing_buy|sell_entry)\(|\bplace_wing\(|"
                        r"\bselect_(?:strike|ic_strikes)\(|\.plan_entry\(|\bcore\.pick\(")
OPEN_GUARDED = re.compile(r"\bopen_(?:block|claim|claim_legs|claim_map|pick)\(|\bclaim_many\(|"
                          r"\bog_entry_skip\(|\b_og_(?:plan|pick)\(|\bskip\(")


def unguarded_opens(src, lines):
    """Of `lines` (added line numbers holding an opening order or a strike
    pick), those in a function that neither asks the guard itself nor is
    called from a function of the same file that does (module level: always)."""
    tree = ast.parse(src)
    funcs = [n for n in ast.walk(tree) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))]
    seg = {id(fn): ast.get_source_segment(src, fn) or "" for fn in funcs}
    asks = [fn for fn in funcs if OPEN_GUARDED.search(seg[id(fn)])]
    out = []
    for n in lines:
        inner = [fn for fn in funcs if fn.lineno <= n <= (fn.end_lineno or fn.lineno)]
        fn = max(inner, key=lambda x: x.lineno) if inner else None
        if fn is not None and (OPEN_GUARDED.search(seg[id(fn)]) or any(
                g is not fn and re.search(r"\b" + re.escape(fn.name) + r"\(", seg[id(g)]) for g in asks)):
            continue
        out.append((n, fn.name if fn is not None else "<module>"))
    return out


def cl27(ctx):
    fs = []
    for f in ctx.files:
        if f.status == "D" or not (f.path.startswith("backend/app/engine/") and f.path.endswith(".py")) \
                or is_test(f.path):
            continue
        lines = [n for n, t in f.added if OPEN_ORDER.search(t) and not t.strip().startswith("#")]
        if lines:
            fs.append((f, lines))
    if not fs:
        return False, [], ""
    out = []
    for f, lines in fs:
        try:
            bad = unguarded_opens(f.new_text(), lines)
        except SyntaxError:
            continue
        for n, name in bad:
            out.append(f"{f.path}:{n} ({name}): an opening order / strike pick that never asks broker_truth "
                       f"open_block / open_pick / open_claim — on a shared account it can BUY what another book is "
                       f"SHORT (or SELL what one holds long): the broker nets them, both books keep their legs and "
                       f"the later exit needs fresh margin (DEF-194: Tigris 2's noon buy). Skip blocked contracts "
                       f"(next strike), claim the pick, open nothing on unreadable holdings — or ack why not")
    return True, out, f"{len(fs)} engine file(s) scanned"

# ── CL-28 strategy code reaches the executor only through its public names (DEF-207) ──
# ── EXEC_PUBLIC_ONLY_20261217 ── every strategy is handed the StrategyExecutor
# facade (ACCT_SWITCH_20261030). It refuses any name that starts with "_"
# (AttributeError; getattr(…, default) quietly gives the default) and passes the
# rest on to the ExecutionRouter, which has no broker_manager. A test fake has
# them all, so the suites pass and LIVE fails. Added lines only: the reaches that
# are already there (BB's GTTMonitor executor._kite(), the executor.broker_manager
# LTP fallbacks of BB and risk_mtm_guard) stay the contract test's KNOWN_GAPS.
EXEC_DIRS = tuple("backend/app/" + d + "/" for d in ("engine", "risk", "trading", "jobs"))
EXEC_REFS = ("executor", "_executor", "ex")
EXEC_REACH = re.compile(r"(?<!\w)(?:[\w.]*\.)?(?:_?executor|ex)\s*\.\s*(?:_\w*|broker_manager)\b"
                        r"|\b(?:getattr|hasattr)\(\s*(?:[\w.]*\.)?(?:_?executor|ex)\s*,\s*[rbuRBU]?['\"]"
                        r"(?:_\w*|broker_manager)['\"]")


def _exec_ref(n):
    """executor / _executor / ex, or an attribute of that name (self.executor, mgr._executor)."""
    return (isinstance(n, ast.Name) and n.id in EXEC_REFS) or (isinstance(n, ast.Attribute) and n.attr in EXEC_REFS)


def _not_public(name):
    return isinstance(name, str) and (name.startswith("_") or name == "broker_manager")


def exec_reaches(src):
    """(first line, last line, what) for each place src reaches a private executor
    name or an executor's broker_manager: executor._x, self.executor.broker_manager,
    getattr / hasattr(executor, "_x")."""
    out = []
    for n in ast.walk(ast.parse(src)):
        if isinstance(n, ast.Attribute) and _exec_ref(n.value) and _not_public(n.attr):
            out.append((n.lineno, n.end_lineno or n.lineno, f"{ast.unparse(n.value)}.{n.attr}"))
        elif (isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id in ("getattr", "hasattr")
              and len(n.args) >= 2 and _exec_ref(n.args[0]) and isinstance(n.args[1], ast.Constant)
              and _not_public(n.args[1].value)):
            out.append((n.lineno, n.end_lineno or n.lineno,
                        f"{n.func.id}({ast.unparse(n.args[0])}, {n.args[1].value!r})"))
    return out


# ── CL-29 an order a strategy places is announced when it fills (DEF-222) ──
# ── FLEET_BOOK_GUARD_20261218 ── an entry or exit reaches Telegram and the Fleet
# Monitor only through a notify_* call (api/telegram_api → monitor/tap); the
# in-app bell (record_alert / _notify) reaches neither. A file that places orders
# and never makes the call trades in silence. Read per file, on purpose: on
# 18 Dec 2026 every engine file that places an order also announces (often from a
# sibling function, which a call-graph rule would miss), except the one this item
# comes from. monitor/book_guard.py is the net behind it at run time.
ANNOUNCE_DIR = "backend/app/engine/"
ENTRY_ORDER = re.compile(r"\.place_(?:buy|wing_buy|sell_entry)\(|\bplace_wing\(|\b_place_and_confirm\(")
EXIT_ORDER = re.compile(r"\.place_(?:buy_exit|market_sell|exit)\(")
ENTRY_SAID = re.compile(r"\bnotify_(?:trade|group)_entry\b")
EXIT_SAID = re.compile(r"\bnotify_(?:sl|tp|manual|group|trade)_exit\b")


def unannounced_orders(src, lines):
    """Of `lines` ((line number, text) of added order lines), those whose file never
    announces that kind of fill: (line number, "entry" | "exit")."""
    code = "\n".join(t for t in src.splitlines() if not t.strip().startswith("#"))
    out = []
    for n, t in lines:
        if ENTRY_ORDER.search(t) and not ENTRY_SAID.search(code):
            out.append((n, "entry"))
        if EXIT_ORDER.search(t) and not EXIT_SAID.search(code):
            out.append((n, "exit"))
    return out


def cl29(ctx):
    fs = []
    for f in ctx.files:
        if f.status == "D" or not (f.path.startswith(ANNOUNCE_DIR) and f.path.endswith(".py")) or is_test(f.path):
            continue
        lines = [(n, t) for n, t in f.added if not t.strip().startswith("#")
                 and (ENTRY_ORDER.search(t) or EXIT_ORDER.search(t))]
        if lines:
            fs.append((f, lines))
    if not fs:
        return False, [], ""
    out = []
    for f, lines in fs:
        for n, what in unannounced_orders(f.new_text(), lines):
            call = "notify_trade_entry / notify_group_entry" if what == "entry" else \
                "notify_sl_exit / notify_tp_exit / notify_manual_exit / notify_group_exit"
            out.append(f"{f.path}:{n}: an {what} order in a file that never calls {call} (app.api.telegram_api) — "
                       f"when it fills, Telegram and the Fleet Monitor hear nothing; the in-app bell (record_alert, "
                       f"_notify) reaches neither (DEF-222: Tigris 2's noon buy, bank re-entry and adjustment buy). "
                       f"Announce the fill where it is booked, with a test that reads the monitor outbox "
                       f"(engine/tsg/test_tsg_v2_landing_alerts.py) — or ack which file announces it")
    return True, out, f"{len(fs)} engine file(s) with a new order line"


def cl28(ctx):
    out, scanned = [], 0
    for f in ctx.files:
        if f.status == "D" or not (f.path.startswith(EXEC_DIRS) and f.path.endswith(".py")) or is_test(f.path):
            continue
        add = {n: t for n, t in f.added if t.strip() and not t.strip().startswith("#")}
        if not add:
            continue
        scanned += 1
        hits = {}
        try:
            for a, b, what in exec_reaches(f.new_text()):
                n = next((k for k in range(a, b + 1) if k in add), None)
                if n is not None:
                    hits.setdefault(n, []).append(what)
        except SyntaxError:        # the file does not parse: read the added lines one by one
            hits = {n: [m.group(0).strip()] for n, t in add.items() for m in [EXEC_REACH.search(t)] if m}
        for n in sorted(hits):
            out.append(f"{f.path}:{n} reaches {', '.join(dict.fromkeys(hits[n]))} — the StrategyExecutor facade "
                       f"every strategy gets refuses any name that starts with '_', and the ExecutionRouter behind "
                       f"it has no broker_manager: it works with a test fake and fails LIVE (DEF-207: Harbor's LIVE "
                       f"buys and exit sells never reached the broker). Use a public executor call (place_buy, "
                       f"place_market_sell, resolve_ltp, get_open_positions_or_none, …); one the router lacks gets "
                       f"a forward on ExecutionRouter (execution/test_execution_router_contract.py)")
    return bool(out), out, (f"{scanned} strategy file(s) scanned" if out else "")

# ── CL-30 a test takes its own temp folder, never a fixed /tmp path ── VET_TMP_TESTS_20261226 ── (DEF-303)
FIXED_TMP = re.compile(r"""['"`](?:/private)?/tmp(?:/|['"`])""")


def cl30(ctx):
    hits = added(ctx, lambda p: is_test(p) and p.endswith((".py", ".mjs", ".js", ".jsx", ".sh")), FIXED_TMP)
    return bool(hits), [f"{p}:{n}: a fixed /tmp path in a test — two runs at the same time share the file and "
                        f"spoil each other (DEF-303: the weekly run and another session's run deleted each other's "
                        f"VET corpus, 'disk I/O error'). Take a folder from tempfile.mkdtemp (Python) or "
                        f"fs.mkdtempSync(path.join(os.tmpdir(), …)) (JS); run_suites.py points TMPDIR at its "
                        f"throw-away HOME, which it removes"
                        for p, n, _t in hits], (hits_note(hits) if hits else "")

# ── CL-31 start work asks the OFF gate and stays off the app's own thread ── OFF_REST_20261228 ── (DEF-391)
NEW_TICKER = re.compile(r"^(?!\s*class\b)[^#]*\b(?:Rotating)?KiteTicker\(")
START_WORK = {"load_instruments_df", "fetch_warmup_sessions", "fetch_today_spot", "load_nifty_weekly_options",
              "load_nifty_weekly_universe", "historical_data"}


def start_work_on_loop(src):
    """(line, name) of each blocking start-up call made directly inside an async def."""
    out = []

    def walk(node, on_loop):
        for ch in ast.iter_child_nodes(node):
            if isinstance(ch, ast.AsyncFunctionDef):
                walk(ch, True)
            elif isinstance(ch, (ast.FunctionDef, ast.Lambda)):
                walk(ch, False)
            else:
                if on_loop and isinstance(ch, ast.Call):
                    name = getattr(ch.func, "id", getattr(ch.func, "attr", ""))
                    if name in START_WORK:
                        out.append((ch.lineno, name))
                walk(ch, on_loop)
    walk(ast.parse(src), False)
    return out


def cl31(ctx):
    import os
    out, trig = [], False
    for p, n, _t in added(ctx, backend_py, NEW_TICKER):
        trig = True
        folder = os.path.dirname(p)
        near = [f.new_text() for f in ctx.files if f.status != "D" and os.path.dirname(f.path) == folder and backend_py(f.path)]
        near += [open(os.path.join(folder, b), encoding="utf-8").read() for b in (os.listdir(folder) if os.path.isdir(folder) else [])
                 if backend_py(f"{folder}/{b}")]
        if not any("off_gate.wait_until_in_use" in t or "strategy.off_gate import" in t for t in near):
            out.append(f"{p}:{n}: opens a price connection to Kite, but nothing beside it asks app/strategy/off_gate — an OFF "
                       f"strategy then takes one of the connections Kite allows (three a key) and its start work holds up the "
                       f"live ones (DEF-391). First line of the loop: await off_gate.wait_until_in_use(STRATEGY_ID)")
    for f in ctx.files:
        if f.status == "D" or not backend_py(f.path) or not f.path.startswith(("backend/app/engine/", "backend/app/marketdata/")):
            continue
        add = {n for n, t in f.added if any(w in t for w in START_WORK)}
        if not add:
            continue
        trig = True
        try:
            hits = [(n, w) for n, w in start_work_on_loop(f.new_text()) if n in add]
        except SyntaxError:
            continue
        out += [f"{f.path}:{n}: {w}() runs in the app's own thread — every page, every other strategy and every stop the app "
                f"watches waits for it (DEF-391: up to 50 s a strategy). Use await off_gate.light / day_file / history / build" for n, w in hits]
    return trig, out, ""


# ── CL-33 a name is defined once in its scope (TD-459, DEF-498) ──
# ── TWICE_NAMED_20270102 ── two changes made at the same time can both add a function of the same name; both go in, Python keeps the later
# one and says nothing. Read per list of statements, so the two branches of an `if` or a `try` are no double. On 2 Jan 2027 it found two
# in the whole repo (DEF-498 and a test class); the three replacements that are meant keep the first one under another name first.
DEFS = (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)


def _let_go(st, name):
    """`_old = name` (also in a tuple) or `del name`: the next definition of this name is meant."""
    def is_it(x):
        return isinstance(x, ast.Name) and x.id == name
    if isinstance(st, ast.Delete):
        return any(is_it(t) for t in st.targets)
    if not isinstance(st, ast.Assign):
        return False
    for t in st.targets:
        both = isinstance(t, ast.Tuple) and isinstance(st.value, ast.Tuple) and len(t.elts) == len(st.value.elts)
        if any(is_it(v) and not is_it(k) for k, v in (zip(t.elts, st.value.elts) if both else [(t, st.value)])):
            return True
    return False


def named_twice(src):
    """[(line, name with its class or function, line of the definition it replaces)]. A definition with a decorator is no double
    (property and setter, overload, route)."""
    out, todo = [], [(ast.parse(src), "")]
    while todo:
        node, scope = todo.pop()
        if isinstance(node, DEFS):
            scope += node.name + "."
        for part in ("body", "orelse", "finalbody"):
            rows, last = getattr(node, part, None), {}
            for i, st in enumerate(rows if isinstance(rows, list) else []):
                if not isinstance(st, DEFS):
                    continue
                j, last[st.name] = last.get(st.name), i
                if (j is not None and not st.decorator_list and not rows[j].decorator_list
                        and not any(_let_go(x, st.name) for x in rows[j + 1:i])):
                    out.append((st.lineno, scope + st.name, rows[j].lineno))
        todo += [(ch, scope) for ch in ast.iter_child_nodes(node)]
    return sorted(out)


def cl33(ctx):
    fs = [f for f in ctx.files if f.status != "D" and f.path.endswith(".py")]
    out = []
    for f in fs:
        try:
            twice = named_twice(f.new_text())
        except (SyntaxError, ValueError):            # (no Python that can be read)
            continue
        out += [f"{f.path}:{n}: {name} is defined a second time and replaces the one at line {first}; Python says nothing, and calls "
                f"meant for the first get this one (DEF-498). Give one of them its own name. If the replacement is meant, keep the "
                f"first under another name before it: _old = {name.rsplit('.', 1)[-1]}" for n, name, first in twice]
    return bool(fs), out, f"{len(fs)} file(s) scanned" if fs else ""


# ── CL-32 the exit order goes out before the message about it (DEF-468) ──
# ── OWN_STOP_20270102 ── notify_critical() sends to Telegram in the same thread and waits up to 10 seconds for each channel: an exit order
# that comes after it waits too. Read per function: what can still run after the message, until the function is left. On 2 Jan 2027 it reported
# five places in the whole app, each of them true: Bollinger V1 and V2, Tomahawk, Scalp V1 twice (DEF-479), and the condors' message about a
# wing above its cap, for which the orders of the entry wait. A message sent through a helper (_alert, _page) is not seen.
SAY_NOW = re.compile(r"(?<!def )\b(?:notify_critical|send_telegram_message)\(")
EXIT_CALLS = {"place_buy_exit", "place_market_sell", "place_exit", "drive_exit_order"}


def _called(n):
    """What it calls: functions of this file (name(…), self.name(…)), and the exit orders of any object."""
    out = set()
    for c in ast.walk(n):
        if isinstance(c, ast.Call):
            f = c.func
            name = getattr(f, "attr", None) or getattr(f, "id", "")
            if isinstance(f, ast.Name) or name in EXIT_CALLS or getattr(getattr(f, "value", None), "id", "") in ("self", "cls"):
                out.add(name)
    return out


def _order_after(fn, line, orders):
    """The line of an exit order that can still go out after `line` in this function: below it, in the next round of a loop around it, or in a
    `finally`. None when there is none."""
    way, block = [], fn                              # from the function inwards to the message
    while block is not None:
        here = None
        for part in ("body", "orelse", "handlers", "finalbody"):
            rows = getattr(block, part, None)
            for i, st in enumerate(rows if isinstance(rows, list) else []):
                if st.lineno <= line <= (st.end_lineno or st.lineno):
                    here = st
                    way.append((block, part, rows, i))
        block = here
    left = []                                        # how the rows are left: a return or raise, continue, break

    def look(rows):
        for st in rows:
            if isinstance(st, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                continue                             # (only defined here)
            if _called(st) & orders:
                return st.lineno
            if isinstance(st, (ast.Return, ast.Raise, ast.Continue, ast.Break)):
                left.append(type(st))
                return None
        return None
    for block, part, rows, i in reversed(way):
        at = None
        if not left and part != "handlers":
            at = look(rows[i + 1:]) or (look(block.orelse) if part == "body" and isinstance(block, ast.Try) and not left else None)
        if at is None and isinstance(block, ast.Try) and part != "finalbody":
            at = look(block.finalbody)
        if at is None and part == "body" and isinstance(block, (ast.For, ast.AsyncFor, ast.While)):
            if not left or left[0] is ast.Continue:
                del left[:]
                at = look([block.test] if isinstance(block, ast.While) else []) or look(rows)
            if left and left[0] in (ast.Continue, ast.Break):
                del left[:]
        if at is not None:
            return at
    return None


def said_before_exit(src, lines):
    """Of `lines` (added line numbers that send a message), those after which the same function can still place an exit order, itself or
    through functions of the same file that lead to one: [(line, function, line of that order)]."""
    tree = ast.parse(src)
    funcs = [n for n in ast.walk(tree) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))]
    calls, orders, n = [(fn.name, _called(fn)) for fn in funcs], set(EXIT_CALLS), 0
    while n != len(orders):
        n = len(orders)
        orders |= {name for name, c in calls if c & orders}
    later = {c.lineno for lam in ast.walk(tree) if isinstance(lam, ast.Lambda) for c in ast.walk(lam) if isinstance(c, ast.Call)}
    out = []
    for line in lines:
        inner = [fn for fn in funcs if fn.lineno <= line <= (fn.end_lineno or fn.lineno)]
        if inner and line not in later:              # (a lambda is run later, by somebody else)
            fn = max(inner, key=lambda x: x.lineno)
            at = _order_after(fn, line, orders)
            if at is not None:
                out.append((line, fn.name, at))
    return out


def cl32(ctx):
    fs = []
    for f in ctx.files:
        if f.status == "D" or not (f.path.startswith(EXEC_DIRS) and f.path.endswith(".py")) or is_test(f.path):
            continue
        lines = [n for n, t in f.added if SAY_NOW.search(t) and not t.strip().startswith("#")]
        if lines:
            fs.append((f, lines))
    if not fs:
        return False, [], ""
    out = []
    for f, lines in fs:
        try:
            bad = said_before_exit(f.new_text(), lines)
        except (SyntaxError, ValueError):            # (no Python that can be read)
            continue
        for n, name, at in bad:
            out.append(f"{f.path}:{n} ({name}): this message goes out before the exit order at line {at}, and the order "
                       f"waits for Telegram, up to 10 seconds for each channel (DEF-468). Collect it and send it when the "
                       f"exit is through: no_answer.page(notify_critical, [...])")
    return True, out, f"{len(fs)} file(s) scanned"


ITEMS = [
    dict(id="CL-01", kind="auto", title="No hard-coded credentials", fn=cl01,
         trigger="an added line assigns a 16+ character literal to a key / secret / token / password name",
         check="blocked unless acked: move it to settings or the environment",
         incidents="DEF-047 (Kite key, secret and a token hard-coded in a readable repo)"),
    dict(id="CL-02", kind="auto", title="Broker reads go through broker_truth", fn=cl02,
         trigger="added .positions() / get_gtts( / get_open_positions( / .gtts() in backend code "
                 "outside broker_truth.py, executors and brokers/",
         check="use read_positions() / read_gtts(): None means unreadable, never an empty list",
         incidents="DEF-003, DEF-005 (false BROKER_EXIT on unreadable answers), DEF-010, DEF-015, DEF-021"),
    dict(id="CL-03", kind="auto", title="New React state read by buildConfig is in its dep array", fn=cl03,
         trigger="a .jsx file that has buildConfig gains a useState",
         check="every new state that a buildConfig* callback reads is in that callback's dep array",
         incidents="stale-closure scar (Backtest form sent an old value; doctrine: same commit as the state)"),
    dict(id="CL-04", kind="auto", title="No new import-time work in api_server.py", fn=cl04,
         trigger="backend/app/api_server.py changes",
         check="no new module-level call (routers / middleware / constructors are fine)",
         incidents="BOOT_ISOLATION (import-time corpus repair blocked the port bind; app looked dead)"),
    dict(id="CL-05", kind="auto", title="Jobs use the app scheduler", fn=cl05,
         trigger="a new Background/AsyncIO/BlockingScheduler( outside api_server.py",
         check="register on the app scheduler (misfire_grace_time 3600, coalesce)",
         incidents="silent missed EOD jobs: APScheduler default misfire_grace_time is 1 s (eod_safety.py)"),
    dict(id="CL-06", kind="ack", title="A CRITICAL fires only when it is really critical", fn=cl06,
         trigger="an added notify_critical( call",
         check="the condition is confirmed (second pass / grace / order still working), not the first look",
         incidents="DEF-030 (09:16 'square-off NOT complete' while still closing), DEF-036 ('did NOT fill' while working)"),
    dict(id="CL-07", kind="auto", title="Fleet shared-strike suites pass", fn=cl07,
         trigger="code under engine/ic, tma, tma2, tsg, vet, execution/ or the exit / reconciliation / store modules changes",
         check="runs test_fleet_live, test_fleet_adversarial, test_safety_layers (+ test_broker_truth for execution/)",
         incidents="DEF-004, DEF-007, DEF-018, DEF-019, DEF-023, DEF-027 (strategies sharing a strike)"),
    dict(id="CL-08", kind="ack", title="Time comparisons are tested on the real clock", fn=cl08,
         trigger="an added comparison with a *_ts / *_epoch / *_ms / minute_of_day value in live code (engine, execution, jobs, …)",
         check="a test uses a real epoch time, and a fail-closed branch has a test proving it can open",
         incidents="TSG_BANK_FIX1 (minute-of-day vs epoch: the guard never fired; toy-integer tests passed)"),
    dict(id="CL-09", kind="ack", title="Layout changes are checked in a real browser", fn=cl09,
         trigger="an added size / grid / flex-basis / absolute-fixed-sticky position value in frontend/src",
         check="checked in Chromium with frontend/uitest (a uitest change in the same commit counts)",
         incidents="HOST_PANEL_FIT (SSR passed, the panel overlapped in the app), DEF-042, DEF-043, DEF-057, DEF-059, DEF-064"),
    dict(id="CL-10", kind="auto", title="No sub-second timing bounds in tests", fn=cl10,
         trigger="an added test line bounds elapsed / took / latency / seconds below 1 s",
         check="use ≥ 1 s or compare against a measured baseline",
         incidents="DEF-037 (0.2 s bound, 0.21 s on the MacBook Air: the apply script aborted)"),
    dict(id="CL-11", kind="auto", title="Apply scripts have the safety shape", fn=cl11,
         trigger="an apply_*.py at the repo root is added or changed",
         check="a dated FENCE, and a way back (.bak-<FENCE> backups or --rollback)",
         incidents="ORB_RECONCILE (working-copy drift), VET_PANEL_V2 (mixed state)"),
    dict(id="CL-12", kind="ack", title="Closes carry their order id and are never silently dropped", fn=cl12,
         trigger="added close_trade( / exit_order_id / 'CLOSED' / BROKER_EXIT in live code (engine, execution, db, jobs, …)",
         check="the close stores its exit order id; a no-op close (row already closed) is logged and alerted",
         incidents="DEF-005 (false BROKER_EXIT), DEF-032 (close dropped silently), DEF-034 (no exit order id)"),
    dict(id="CL-13", kind="ack", title="Live change keeps the backtest in step", fn=cl13,
         trigger="a strategy's engine/<s>/ entry / exit / stop / target / strike logic changes with nothing under its backtest/<s>/",
         check="the backtest runner still matches live (parity suite / runner sim); backtest follows live",
         incidents="parity-by-construction; Backtest-matches-live rule (31 Oct)"),
    dict(id="CL-14", kind="ack", title="A strategy does not need another strategy running", fn=cl14,
         trigger="engine/<s>/ gains an import from another strategy's package",
         check="it is shared code only — works when that strategy is off or not licensed",
         incidents="strategy independence rule (15 Oct: any strategy can be licensed alone)"),
    dict(id="CL-15", kind="auto", title="Suite runners never hand a suite the real HOME", fn=cl15,
         trigger="a suite runner changes (run_suites.py, regression/master_suite.py, mutation/mutmut_run.py, ci/run_ci_suites.py)",
         check="each suite runs with HOME pointed at a throw-away folder (isolate_home / plan(home=…) / HOME=<tmp>)",
         incidents="DEF-094 (master suite: fake LIVE ORB trades in app.db, Zerodha / Telegram credentials replaced)"),
    dict(id="CL-16", kind="auto", title="A Settings mode change takes effect without a restart", fn=cl16,
         trigger="an engine file (backend/app/engine/**, not tests) gains a line with get_executor_for_strategy( "
                 "or trade_execution_mode",
         check="the executor is not built only under `if mode == LIVE` at arm — pre-build it whatever the mode, "
               "read the mode at entry (engine/test_mode_follow_fleet.py)",
         incidents="DEF-102 (25 Nov: VET armed PAPER at 08:30, Settings LIVE at 08:46, the 09:20 entry booked PAPER)"),
    dict(id="CL-17", kind="auto", title="A pre-commit hook never stages files", fn=cl17,
         trigger="a hook script under scripts/hooks/ is added or changed",
         check="no `git add` / `git stage` call: a hook that regenerates a file rewrites it, exits 1 and asks "
               "for `git add … and commit again`",
         incidents="DEF-060 (18 Nov: repo-map-refresh git-added REPO_MAP.md that also had unstaged edits; the "
                   "commit aborted with 'patch does not apply', the edits left only in ~/.cache/pre-commit)"),
    dict(id="CL-18", kind="auto", title="Suite runners see a missing pytest as 'not runnable here', not a failure",
         fn=cl18,
         trigger="a suite runner that reads 'No module named' from a suite's output changes",
         check="it recognises the bare '<python>: No module named pytest' line of python -m too, not only "
               "\"No module named 'x'\"",
         incidents="DEF-098 (run_suites.py counted every pytest suite as FAILED on Anbu's Mac: the venv has no pytest)"),
    dict(id="CL-19", kind="auto", title="A crontab edit keeps working when the crontab is empty", fn=cl19,
         trigger="an added line reads `crontab -l` (deploy / setup scripts)",
         check="a `crontab -l | grep …` read is guarded with `|| true`, so an empty crontab under set -e still "
               "gets the new line (and a check after it that the line is there)",
         incidents="DEF-109 (27 Nov: the license and monitor deploys installed an EMPTY root crontab: no nightly "
                   "licenses.db backup had ever run)"),
    dict(id="CL-20", kind="auto", title="A new server module is in its deploy script", fn=cl20,
         trigger="a new non-test .py directly under license_server/ or monitor_server/",
         check="its deploy-*.command copies it (named in the list, or the list is built from *.py); "
               "a local-only tool takes an ack",
         incidents="DEF-110 (27 Nov: accounts.py was not in deploy-monitor.command's list; scalp-monitor "
                   "crash-looped ~1 min on its first import)"),
    dict(id="CL-21", kind="auto", title="A release version bump also stamps the backend", fn=cl21,
         trigger="desktop/src-tauri/tauri.conf.json changes its top-level \"version\"",
         check="backend/app/version_stamp.txt is in the same commit with the same version",
         incidents="DEF-112 (27 Nov: v12.0.22 cut with the old desktop/deploy-scalp.command; builds reported "
                   "v12.0.21 to the backend, every install showed a false update banner)"),
    dict(id="CL-22", kind="auto", title="Apply scripts run their tests with a throw-away HOME", fn=cl22,
         trigger="an apply_*.py at the repo root that runs test suites is added or changed",
         check="the tests' env points HOME at a temp folder (env[\"HOME\"] = tempfile.mkdtemp(…)), never the caller's",
         incidents="DEF-113 (27 Nov: apply_fleet_monitor.py ran test_tg_personal_alerts.py with the real HOME; "
                   "~/.scalp-app/zerodha/credentials.json became api_key 'k1' and the next Kite login failed)"),
    dict(id="CL-23", kind="auto", title="An imported app.* module is in git", fn=cl23,
         trigger="an added `import app.…` / `from app.… import` line in backend/app (lazy ones too)",
         check="the module's file is tracked, or added in the same commit — not only on this disk "
               "(untracked, or caught by a .gitignore rule): CI builds every release from git",
         incidents="DEF-135 (6 Dec: `tools/` in .gitignore kept backend/app/backtest/tools/ out of git "
                   "from 2 Aug; every CI release lacked the corpus sanitizer), f71ddf50 (29 Jun: "
                   "candle_source.py itself had never been committed)"),
    dict(id="CL-24", kind="auto", title="A CI tool fetched with npx is pinned to an exact version", fn=cl24,
         trigger="an added line in .github/workflows/*.yml runs `npx`",
         check="the package carries an exact version (pkg@x.y.z); a `tauri signer sign` call drops the "
               "TAURI_SIGNING_* env (env -u …) because it passes the key with -f",
         incidents="DEF-140 (8 Dec: v12.0.51's Linux job ran npx @tauri-apps/cli@2, by then 2.13, which refused "
                   "-f together with the TAURI_SIGNING_PRIVATE_KEY env; no Linux package was published)"),
    dict(id="CL-25", kind="auto", title="A release script deletes a tag only after proving its build failed", fn=cl25,
         trigger="an added line in a .command / .sh script deletes a remote tag (git push … :refs/tags/… or "
                 "--delete) or a GitHub release (gh release delete)",
         check="the script checks the tag's build with `gh run list` before that line (a run queued, running or "
               "succeeded is someone's live release; only a failed / cancelled build of HEAD may be deleted)",
         incidents="DEF-185 (16 Dec: deploy-scalp.command found nothing to commit, so a piped 'y' answered "
                   "'Delete existing tag (and release)?': it deleted another session's v12.0.78 tag and "
                   "scalp-app release while that build ran)"),
    dict(id="CL-26", kind="auto", title="The portal's Settings tables follow the app's Settings page", fn=cl26,
         trigger="a change to frontend/src/pages/Settings.jsx, to monitor_server/support_labels.py / support_schema.py, "
                 "or to their generators (scripts/gen_support_labels.py, gen_support_schema.py)",
         check="both generators' --check pass: the portal's Settings tab (labels and layout) matches the app's page",
         incidents="DEF-186 (16 Dec: Tigris 2 Edition 1.1 (f1a524a4) changed Settings.jsx without regenerating; the "
                   "portal's Settings tab lacked 'Buy after the basket SL: from' and showed the old ₹4,500 helper "
                   "texts, and TC-MONSRV-0115 / 0119 failed on main)"),
    dict(id="CL-27", kind="auto", title="An opening order asks the account-wide guard first", fn=cl27,
         trigger="an added .place_buy( / .place_wing_buy( / .place_sell_entry( / place_wing( / select_strike( / "
                 "select_ic_strikes( / .plan_entry( / core.pick( line in backend/app/engine/** (not tests)",
         check="its function, or a function of the same file that calls it, asks broker_truth (open_block / "
               "open_pick / open_claim*, or takes a skip( filter): blocked contracts give the next strike, the pick "
               "is claimed, unreadable holdings open nothing",
         incidents="DEF-194 (17 Dec: Tigris 2's noon buy, v12.0.86, skipped only the basket's own contracts — "
                   "it could buy a CE another strategy was short on the same Zerodha account), DEF-195…DEF-206 "
                   "(Tigris adjustment / basket / bank legs, Icarus / Icefield condors, Velvet's far wing, picks "
                   "unreserved for a minute, unreadable holdings let through)"),
    dict(id="CL-28", kind="auto", title="Strategy code reaches the executor only through its public names", fn=cl28,
         trigger="an added line in backend/app/engine, risk, trading or jobs (not tests) reaches a private executor "
                 "name (executor._x / self.executor._x, getattr / hasattr(executor, '_x')) or an executor's "
                 "broker_manager",
         check="fails, naming the line: the StrategyExecutor facade refuses every name that starts with '_' and the "
               "router behind it has no broker_manager — use a public executor call; one the router lacks gets a "
               "forward there (execution/test_execution_router_contract.py)",
         incidents="DEF-207 (17 Dec: Harbor (HA_V1) built its LIVE orders through executor.broker_manager and "
                   "executor._relay_call; through the facade every LIVE buy was refused as 'trade session not "
                   "ready' and every exit sell failed, and no suite caught it: the test fakes had both)"),
    dict(id="CL-29", kind="auto", title="An order a strategy places is announced when it fills", fn=cl29,
         trigger="an added line in backend/app/engine/** (not tests) places an entry order (.place_buy( / "
                 ".place_wing_buy( / .place_sell_entry( / place_wing( / _place_and_confirm() or an exit order "
                 "(.place_buy_exit( / .place_market_sell( / .place_exit()",
         check="the same file calls notify_trade_entry / notify_group_entry (entry) or a notify_*_exit (exit) of "
               "app.api.telegram_api: that call is the only road to Telegram and the Fleet Monitor; a file whose "
               "fills another file announces takes an ack naming it",
         incidents="DEF-222 (18 Dec: Tigris 2 LIVE on the VPS — the 12:00 noon buy was at the broker and in the "
                   "trade book, the Fleet Monitor's Timeline and Telegram trades channel never showed it; "
                   "tsg_v2_manager._land rang only the in-app bell for the noon buy, the bank re-entry and the "
                   "adjustment buy, since v12.0.75)"),
    dict(id="CL-30", kind="auto", title="A test takes its own temp folder, never a fixed /tmp path", fn=cl30,
         trigger="an added line in a test file (test_*.py / .mjs / .js / .jsx / .sh, tests/, uitest/) quotes a "
                 "path in /tmp or /private/tmp",
         check="fails, naming the line: the file goes in a tempfile.mkdtemp / fs.mkdtempSync folder of the run's "
               "own, so two runs at the same time never share it",
         incidents="DEF-303 (25 Dec 2026: the weekly regression run and another Claude session ran the VET "
                   "backtest suites at once; test_vet_hedge_leg.py failed with 'disk I/O error' and "
                   "test_vet_roll_coverage.py with KeyError 'diag_vet', because both built their corpus in "
                   "/tmp/vet_hedge_test.db and /tmp/vet_roll.db; four more VET tests had the same pattern)"),
    dict(id="CL-31", kind="auto", title="Start work asks the OFF gate and stays off the app's thread", fn=cl31,
         trigger="an added line in backend/app (not tests) makes a KiteTicker / RotatingKiteTicker, or an added line in "
                 "engine/ or marketdata/ calls load_instruments_df, fetch_warmup_sessions, fetch_today_spot, "
                 "load_nifty_weekly_options, load_nifty_weekly_universe or historical_data",
         check="a file in the same folder asks app/strategy/off_gate before the loop starts; none of those calls is made "
               "directly inside an async def (a worker thread runs them: off_gate.light / history / build)",
         incidents="DEF-391 (28 Dec 2026: Dhivakar's VPS got a licence for every strategy; the ones on OFF were started all the "
                   "same: six price connections on one Kite key instead of three, and a restart of 1 min 40 s, in which the "
                   "LIVE strategies waited for the warm-up of strategies nobody used)"),
    dict(id="CL-32", kind="auto", title="The exit order goes out before the message about it", fn=cl32,
         trigger="an added line in backend/app engine, risk, trading or jobs (not tests) calls notify_critical( or "
                 "send_telegram_message(",
         check="no exit order (place_buy_exit / place_market_sell / place_exit / drive_exit_order, or a function of the same "
               "file that leads to one) can still go out after it in the same function: below it, in the next round of a loop, "
               "in a finally; the message is collected and sent after the exit, on its own thread (no_answer.page)",
         incidents="DEF-468 (2 Jan 2027: a forced exit of Icarus, Icefield or Timberwolf whose stop order could not be taken "
                   "off first told the user so, and the exit order waited for Telegram; with Telegram hanging 20 seconds the "
                   "condor's second short waited a minute)"),
    dict(id="CL-33", kind="auto", title="A name is defined once in its scope", fn=cl33,
         trigger="a .py file is added or changed",
         check="no function, method or class is defined twice in the same list of statements of the file. Fine: one of the two "
               "has a decorator, they stand in two branches of an if / try, or the first is kept under another name before "
               "the second (_old = name)",
         incidents="TD-459 (2 Jan 2027: two open changes both added _tell to ICGroupManager, with other arguments; both apply "
                   "scripts went in, and the calls of the one would have raised a TypeError on the way of real orders), DEF-498 "
                   "(the website ticker's _px replaced by a later _px, unseen for twelve days)"),
]
