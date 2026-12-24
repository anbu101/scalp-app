# backend/app/utils/test_secret_files.py — ── BACKUPS_20261224 ── (TD-344, DEF-255) TC-BKUP-0010…0014
# The one list of files that hold a login, and the two copies of it (VPS uploader, licence server).
#   python3 scripts/run_suites.py backend/app/utils/test_secret_files.py
import ast
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve()
sys.path.insert(0, str(HERE.parents[2]))
from app.utils.secret_files import secret_part   # noqa: E402

REPO = HERE.parents[3]
APP = REPO / "backend" / "app"
fails, n = [], 0


def check(name, ok, d=""):
    global n
    n += 1
    print(("  PASS  " if ok else "  FAIL  ") + name + ("" if ok else f"  [{str(d)[:500]}]"))
    if not ok:
        fails.append(name)


# every file the app writes a login, token or key to (writer in secret_files.py's header)
SECRET = ["zerodha/credentials.json", "zerodha/access_token.json", "zerodha/access_token_trade.json", "zerodha/profile.json",
          "angelone/credentials.json", "angelone/session.json", "relay_config.json", "telegram_config.json",
          "config/telegram_config.json", "state/dhan_creds.json", "state/ai_settings.json", "state/fleet_view_session.json",
          "config/tvx_v1.json", "zerodha_token.json"]
check("TC-BKUP-0010 every file the app keeps a login, token or key in is on the list, where it is written today",
      all(secret_part(x) for x in SECRET), [x for x in SECRET if not secret_part(x)])

odd = ["state/a/b/zerodha/credentials.json", "Zerodha/credentials.json", ".scalp-app/state/DHAN_CREDS.JSON",
       "relay_config.json.bak-20260715", "exports/telegram_config copy.json", "state/fleet_view_session.json.tmp",
       ".relay_config.json.x9f", "data\\angelone\\session.json", "zerodha.bak-1/credentials.json", "state/server.pem",
       "strategies/credentials.json", "./state/./ai_settings.json"]
check("TC-BKUP-0011 at any depth, in any case, with Windows separators, and for copies, .bak and half-written files",
      all(secret_part(x) for x in odd), [x for x in odd if not secret_part(x)])

KEEP = ["data/app.db", "state/TSG_V1_session.json", "state/TSG_V2_session.json", "state/IC_V4_carry.json",
        "state/IC_V4_session.json", "state/futures_token_registry.json", "state/app_orders_20261224.txt",
        "state/IC_V4_day_latch.json", "strategies/IC_V4.json", "app_settings.json", "exports/trust_config.json",
        "slippage/slippage.db", "license/license_key.txt", "license/token.jwt", "state/support.json", "", ".scalp-app"]
check("TC-BKUP-0012 trades, positions, strategy state and settings are never mistaken for a login (a strategy's "
      "session file, the instrument-token list), and the licence stays allowed in a VPS's off-site copy",
      not [x for x in KEEP if secret_part(x)], [x for x in KEEP if secret_part(x)])


def block(p: Path) -> str:
    s = p.read_text(encoding="utf-8")
    a, b = "# >>> SECRET-LIST\n", "# <<< SECRET-LIST"
    return s[s.index(a):s.index(b)] if a in s and b in s else ""


one = block(APP / "utils" / "secret_files.py")
two, three = block(REPO / "vps" / "scalp_vps_backup.py"), block(REPO / "license_server" / "vps_backups.py")
check("TC-BKUP-0013 the VPS uploader and the licence server carry exactly the app's list",
      len(one) > 400 and one == two == three, (len(one), len(two), len(three)))

# A new file with a login-like name must be put on the list (or named here as harmless).
SMELLS = re.compile(r"cred|secret|token|passw|session|api_?key|private|_auth|totp|telegram_config|relay_config|\.(pem|key|jwt)$", re.I)
HARMLESS = {
    "_session.json", "session.json", "IC_V1_session.json", "TSG_V1_session.json",   # a strategy's own day state (angelone/session.json: by folder)
    "futures_token_registry.json", "zerodha_tokens.csv",                            # instrument numbers, not logins
    "token.jwt", "license_key.txt",                                                 # license/: see secret_files.py
}
found = {}
for p in sorted(APP.rglob("*.py")):
    rel = p.relative_to(APP).as_posix()
    if p.name.startswith("test_") or "/tests/" in "/" + rel or rel == "utils/secret_files.py":
        continue
    for node in ast.walk(ast.parse(p.read_text(encoding="utf-8"))):
        if isinstance(node, ast.Constant) and isinstance(node.value, str) and len(node.value) < 60:
            v = node.value.replace("\\", "/").split("/")[-1]
            if re.fullmatch(r"[\w.\-]+\.(json|txt|jwt|pem|key|csv|db|ini|cfg)", v) and SMELLS.search(v):
                found.setdefault(v, rel)
unlisted = {v: r for v, r in found.items() if not secret_part(v) and v not in HARMLESS}
check("TC-BKUP-0014 a file name in the app's code that looks like a login is either on the list or named here as "
      "harmless, so a new one cannot be forgotten", not unlisted and "dhan_creds.json" in found, unlisted)

print(f"\n{n - len(fails)} passed, {len(fails)} failed")
sys.exit(1 if fails else 0)
