#!/usr/bin/env python3
# scripts/test_trust_export_machine.py — ── TRUST_RESCUE_KIT_20261217 ── (TD-274) TC-TRUST-0001…0012, 0034…0039
#
# scripts/trust_export_machine.command is the one-off export Dhivakar runs on his Mac to save the Mac LIVE
# month (5 Nov 2026 to the day it runs). It must only READ ~/.scalp-app, copy the trading records, never copy
# a secret, hide the account's client id, name and chat ids in every copy (and leave out any copy that still
# holds one), hide token-shaped values in the day logs, keep strategy settings byte-exact, and leave one
# archive + checksum. Every check here runs on a made-up ~/.scalp-app in a throw-away folder; the real one is
# never touched.
#
#   python3 scripts/test_trust_export_machine.py
import hashlib
import json
import os
import shutil
import sqlite3
import subprocess
import sys
import tarfile
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
KIT = HERE / "trust_export_machine.command"
FAILS, PASSES = [], [0]


def check(tc, name, cond, detail=""):
    if cond:
        PASSES[0] += 1
        print(f"  ok   {tc} {name}")
    else:
        FAILS.append(f"{tc} {name}")
        print(f"  FAIL {tc} {name}  -> {str(detail)[:600]}")


def tree_state(root: Path) -> dict:
    """path -> (sha256, size, mtime_ns) of every file under root."""
    out = {}
    for p in sorted(root.rglob("*")):
        if p.is_file():
            b = p.read_bytes()
            st = p.stat()
            out[str(p.relative_to(root))] = (hashlib.sha256(b).hexdigest(), st.st_size, st.st_mtime_ns)
    return out


BOT = "123456789:AAH" + "x" * 32                    # Telegram bot token shape
LIC = "SCLP-AB12-CD34-EF56"                          # licence key shape
ACCESS = "abcd1234efgh5678ijkl9012mnop3456"
OID = "251116000123456"                              # an order id: must survive redaction
SYM = "NIFTY26N1725750CE"
CLIENT = "ZX9876"                                    # the account's client id (made up)
PNAME = "Ravi Kumar"                                 # the account holder's name (made up)
CHAT = "987654321"                                   # Telegram chat ids (made up)
CHAT2 = "112233445"
CFG = '{"atm_offset": -1, "flip_guard_enabled": false, "hedge_max_premium": 5, "lots": 1}'
SECRETS = (BOT, LIC, ACCESS, "s3cr3t", "hunter22", CLIENT, PNAME, CHAT, CHAT2)
DAYS_IN = ("2026-11-05", "2026-11-20", "2026-12-16")
DAYS_OUT = ("2026-11-04", "2099-01-01")              # before the window, after today


def make_app(root: Path) -> tuple:
    app = root / ".scalp-app"
    (app / "data").mkdir(parents=True)
    # app.db in WAL mode with rows still in the -wal (the app is running): the export must read them.
    db = sqlite3.connect(app / "data" / "app.db")
    db.execute("PRAGMA journal_mode=WAL")
    db.execute("PRAGMA wal_autocheckpoint=0")
    db.execute("CREATE TABLE vet_trades (id INTEGER PRIMARY KEY, tradingsymbol TEXT, mode TEXT, entry_order_id TEXT, "
               "exit_reason TEXT, entry_price REAL, note TEXT)")
    db.execute("CREATE TABLE tma2_trades (id INTEGER PRIMARY KEY, tradingsymbol TEXT, mode TEXT, entry_order_id TEXT)")
    db.execute("CREATE TABLE tma_trades (id INTEGER PRIMARY KEY, tradingsymbol TEXT)")
    db.execute("CREATE TABLE trades (trade_id TEXT PRIMARY KEY, strategy_id TEXT, symbol TEXT, buy_order_id TEXT)")
    db.execute("CREATE TABLE paper_trades (id INTEGER PRIMARY KEY, strategy_name TEXT)")
    db.execute("CREATE TABLE kite_session (user_id TEXT, access_token TEXT)")       # never copied
    db.execute("CREATE TABLE app_settings (k TEXT, v TEXT)")                        # never copied
    db.execute("CREATE TABLE margin_samples (ts INTEGER, used REAL)")               # never copied
    db.commit()
    db.executemany("INSERT INTO vet_trades (tradingsymbol, mode, entry_order_id, exit_reason, entry_price, note) "
                   "VALUES (?,?,?,?,?,?)", [(SYM, "LIVE", OID, "KILL", 101.5, f"RMS: {CLIENT} margin short"),
                                            (SYM, "LIVE", "251116000999999", "FLIP", 99.0, "")])
    db.execute("INSERT INTO tma2_trades (tradingsymbol, mode, entry_order_id) VALUES (?,?,?)", (SYM, "LIVE", OID))
    db.execute("INSERT INTO tma_trades (tradingsymbol) VALUES (?)", (SYM,))
    db.execute("INSERT INTO trades VALUES ('t1','IC_V2',?,?)", (SYM, OID))
    db.execute("INSERT INTO kite_session VALUES (?, ?)", (CLIENT, ACCESS))
    db.execute("INSERT INTO app_settings VALUES ('tg', ?)", (BOT,))
    db.commit()                                   # stays in app.db-wal (no checkpoint), connection kept open
    # slippage.db without a -wal file (journal mode DELETE): opened immutable, no file may appear next to it.
    (app / "slippage").mkdir()
    s = sqlite3.connect(app / "slippage" / "slippage.db")
    s.execute("CREATE TABLE order_stamps (order_id TEXT, op TEXT, ref_ltp REAL, error TEXT)")
    s.execute("INSERT INTO order_stamps VALUES (?, 'SELL_ENTRY', 100.0, ?)", (OID, f"Insufficient funds for {CLIENT}"))
    s.execute("CREATE TABLE stash (k TEXT)")                                        # not on the list
    s.commit()
    s.close()
    (app / "recon").mkdir()
    r = sqlite3.connect(app / "recon" / "recon.db")
    r.execute("CREATE TABLE recon_runs (ts INTEGER)")
    r.execute("INSERT INTO recon_runs VALUES (1)")
    r.commit()
    r.close()
    # recorder: bars must never leave; meta tables must, with config_json byte-exact.
    (app / "backtest" / "recorder").mkdir(parents=True)
    n = sqlite3.connect(app / "backtest" / "recorder" / "NIFTY.db")
    n.execute("CREATE TABLE backtest_candles_1m (tradingsymbol TEXT, ts INTEGER, close REAL)")
    n.executemany("INSERT INTO backtest_candles_1m VALUES (?,?,?)", [(SYM, i, 1.0) for i in range(500)])
    n.execute("CREATE TABLE session_config (day TEXT, strategy_id TEXT, mode TEXT, config_json TEXT, config_hash TEXT)")
    n.execute("INSERT INTO session_config VALUES ('2026-11-20','VET_V1','LIVE',?,?)",
              (CFG, hashlib.sha256(CFG.encode()).hexdigest()[:16]))
    n.execute("CREATE TABLE config_changes (ts INTEGER, strategy_id TEXT)")
    n.execute("CREATE TABLE day_status (day TEXT, grade TEXT)")
    n.execute("INSERT INTO day_status VALUES ('2026-11-20','clean')")
    n.execute("CREATE TABLE parity_results (day TEXT, strategy_id TEXT, book TEXT)")
    n.execute("INSERT INTO parity_results VALUES ('2026-11-20','VET_V1','LIVE')")
    n.execute("CREATE TABLE pull_log (ts INTEGER)")                                 # not on the list
    n.commit()
    n.close()
    # files that must never be copied (the kit reads profile + telegram only to learn what to hide)
    for d, f, body in [("zerodha", "credentials.json", '{"api_key": "k1", "api_secret": "s3cr3t"}'),
                       ("zerodha", "profile.json", json.dumps({"user_id": CLIENT, "user_name": PNAME,
                                                               "user_shortname": "Ravi"}, indent=2)),
                       ("angelone", "creds.json", "{}"), ("license", "license_key.txt", LIC),
                       ("config", "x.json", "{}")]:
        (app / d).mkdir(exist_ok=True)
        (app / d / f).write_text(body)
    (app / "telegram_config.json").write_text(json.dumps({"bot_token": BOT, "chat_id": CHAT, "chat_ids": [int(CHAT), int(CHAT2)]}))
    for f in ("relay_config.json", "telegram_chat_history.json", "app_settings.json", "setup_state.json"):
        (app / f).write_text('{"bot_token": "%s", "chat": %s}' % (BOT, CHAT))
    # what must be copied
    (app / "strategies").mkdir()
    (app / "strategies" / "VET_V1.json").write_text(CFG)
    (app / "strategies" / "VET_V1.json.bak-VET_ED31_20261213").write_text(CFG)
    (app / "strategy_config.json").write_text("{}")
    (app / "global_config.json").write_text('{"trade_on": true, "bot_token": "%s"}' % BOT)
    (app / "VERSION").write_text("app = scalp-app\nversion = 12.0.85\ninstalled_at = 2026-11-10T09:00:00\n")
    (app / "state").mkdir()
    for f, body in [("app_orders_20261120.txt", OID + "\n"), ("app_orders_20261020.txt", OID + "\n"),
                    ("app_orders_20261120.txt.bak-X", OID + "\n"), ("vet_kill_block.json", '{"side": "PE"}'),
                    ("IC_V2_carry.json", '{"groups": 1}'), ("dhan_creds.json", '{"access_token": "%s"}' % ACCESS),
                    ("fleet_view_session.json", '{"token": "%s"}' % ACCESS), ("ai_settings.json", "{}")]:
        (app / "state" / f).write_text(body)
    for d in ("vet_capture", "tma2_capture", "tma_capture"):
        (app / d).mkdir()
        for day in DAYS_IN + DAYS_OUT:
            (app / d / f"{day}.jsonl").write_text('{"sym": "SPOT", "close": 1}\n')
    (app / "trade_intents").mkdir()
    (app / "trade_intents" / "VET_V1.json").write_text("{}")
    (app / "logs").mkdir()
    secret_lines = (f"[TG] POST https://api.telegram.org/bot{BOT}/sendMessage chat {CHAT}\n"
                    f"licence {LIC} ok\n"
                    f"kite login access_token={ACCESS} user_id: AB1234\n"
                    f'{{"api_secret": "{ACCESS}", "password": "hunter22"}}\n'
                    f"Authorization: token abc:{ACCESS}\n"
                    f"[KITE] profile {CLIENT} ({PNAME}) ok\n"
                    f"[VET] SELL {SYM} qty 65 order {OID} filled 101.5\n")
    for day in DAYS_IN + DAYS_OUT:
        (app / "logs" / f"{day}.log").write_text(secret_lines)
    (app / "logs" / "backend.log").write_text(secret_lines)
    return app, db


def run_kit(home: Path, app: Path, out: Path, **env_extra):
    env = dict(os.environ, HOME=str(home), SCALP_RESCUE_APP=str(app), SCALP_RESCUE_OUT=str(out),
               SCALP_RESCUE_NO_OPEN="1", TMPDIR=str(home / "tmp"))
    for k in ("SCALP_RESCUE_FROM", "SCALP_RESCUE_TO", "SCALP_RESCUE_PERL"):
        env.pop(k, None)
    (home / "tmp").mkdir(exist_ok=True)
    env.update(env_extra)
    return subprocess.run(["bash", str(KIT)], env=env, capture_output=True, text=True, timeout=300, stdin=subprocess.DEVNULL)


def unpack(out: Path, dest: Path):
    arcs = sorted(out.glob("scalp-rescue-*.tar.gz"))
    if not arcs:
        return None, None
    with tarfile.open(arcs[-1]) as t:
        try:
            t.extractall(dest, filter="data")
        except TypeError:
            t.extractall(dest)
    roots = [p for p in dest.iterdir() if p.is_dir()]
    return arcs[-1], (roots[0] if roots else None)


def tables(db: Path) -> set:
    c = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
    try:
        return {r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    finally:
        c.close()


def one(db: Path, sql: str):
    c = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
    try:
        return c.execute(sql).fetchone()
    finally:
        c.close()


ESC_CLIENT = "QW4321"
ESC_NAME = "Meena R\u0101j"                  # stored as "Meena R\\u0101j" in profile.json (json.dump, ensure_ascii)
ESC_SHORT = "D'Souza Anil"
ESC_CHAT = "555123987"
ESC_VALUES = (ESC_CLIENT, ESC_NAME, "Meena R\\u0101j", ESC_SHORT, "D''Souza", ESC_CHAT)


def rows(db: Path, sql: str) -> list:
    c = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
    try:
        return c.execute(sql).fetchall()
    finally:
        c.close()


def leaks(st: Path, values) -> list:
    """values found in any file of the archive: bytes, any case, UTF-8."""
    blob = b"".join(p.read_bytes() for p in st.rglob("*") if p.is_file()).lower()
    return [v for v in values if v.lower().encode("utf-8") in blob]


def fresh_run(root: Path, name: str, no_profile=False, backend_lines=(), day_lines=None, escapes=False):
    """A new made-up ~/.scalp-app (the WAL connection closed), changed as asked, one kit run, unpacked."""
    home = root / name
    home.mkdir()
    app, db = make_app(home)
    db.close()
    if no_profile:
        (app / "zerodha" / "profile.json").unlink()
    if backend_lines:
        (app / "logs" / "backend.log").write_text("".join(backend_lines))
    if day_lines is not None:
        for day in DAYS_IN + DAYS_OUT:
            (app / "logs" / f"{day}.log").write_text("".join(day_lines))
    if escapes:
        (app / "zerodha" / "profile.json").write_text(json.dumps(
            {"user_id": ESC_CLIENT, "user_name": ESC_NAME, "user_shortname": ESC_SHORT}, indent=2))
        (app / "telegram_config.json").write_text(json.dumps({"bot_token": BOT, "chat_id": ESC_CHAT}))
        c = sqlite3.connect(app / "data" / "app.db")
        c.execute("ALTER TABLE vet_trades ADD COLUMN chat INTEGER")
        c.execute("UPDATE vet_trades SET chat = 65 WHERE id = 2")
        c.executemany("INSERT INTO vet_trades (tradingsymbol, mode, exit_reason, note, chat) VALUES (?,?,?,?,?)", [
            (SYM, "LIVE", "KILL", f"Kite RMS rejection:\n{ESC_CLIENT} margin\n{ESC_NAME}", int(ESC_CHAT)),
            (SYM, "LIVE", "FLIP", f"tab\t{ESC_CHAT}\tend", 65),
            (SYM, "LIVE", "FLIP", f"by {ESC_SHORT} ok", 65)])
        c.commit()
        c.close()
        (app / "trade_intents" / "VET_V1.json").write_text(json.dumps(
            {"last_error": f"Kite: order rejected\n{ESC_CLIENT} RMS margin\t{ESC_NAME}"}))
        (app / "state" / "VET_V1_exit_intent.json").write_text(json.dumps({"why": f"RMS\n{ESC_CHAT}"}))
        lines = (f"err: 'RMS:\\n{ESC_CLIENT} margin short'\n", f"GET /x?q=%22{ESC_CLIENT}%22\n",
                 f'"PnL\\n{ESC_CHAT} ok"\n', f"[ZERODHA] Connected as {ESC_NAME}\n", f"note by {ESC_SHORT}\n",
                 "headers={'Authorization': 'token kiteapikey1:ACCESSTOKENVALUE1abcdef'}\n",
                 '{"totp_secret": "JBSWY3DPEHPK3PXPSECRET1"}\n', "kite_access_token=ACCESSTOKENVALUE2abcdef\n",
                 '{"jwtToken": "eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxMjM0NTY3ODkwIn0.c2lnbmF0dXJlX3Zh"}\n',
                 'tick {"instrument_token": 256265, "ltp": 101.5}\n', "[WS][FUT_TICK] token=13368834 ltp=26010\n", "[BB] ready recorded (token=13368834)\n",
                 '{"api_key": "12345678", "totp": "654321"}\n', f"RMS: entity account-{ESC_CLIENT} margin\n",
                 f"[VET] SELL {SYM} qty 65 order {OID} filled 101.5\n")
        for day in DAYS_IN:
            (app / "logs" / f"{day}.log").write_text("".join(lines))
    out = home / "Desktop"
    r = run_kit(home, app, out)
    _, st = unpack(out, root / ("x_" + name))
    return home, st, r


def main():
    if not shutil.which("bash") or not (shutil.which("sqlite3") or os.path.exists("/usr/bin/sqlite3")):
        print("SKIP: bash or sqlite3 is not on this machine")
        return 0
    root = Path(tempfile.mkdtemp(prefix="trust_export_test_"))
    try:
        home = root / "home"
        home.mkdir()
        app, live_db = make_app(home)
        before = tree_state(app)
        out = home / "Desktop"
        r = run_kit(home, app, out)
        after = tree_state(app)

        print("TC-TRUST-0001 — read-only: nothing in the app folder changes, no -wal/-shm appears")
        check("TC-TRUST-0001", "kit exits 0", r.returncode == 0, r.stdout[-800:] + r.stderr[-800:])
        # every reader of a WAL database leaves its read mark in the -shm index (the app does it all day):
        # the -shm may change; the databases, the -wal and every other file may not, and nothing may appear.
        check("TC-TRUST-0001", "same files", set(before) == set(after), set(before) ^ set(after))
        changed = [k for k in before if not k.endswith("-shm") and before[k] != after.get(k)]
        check("TC-TRUST-0001", "same bytes and mtimes (databases, -wal, logs, settings)", not changed, changed)
        check("TC-TRUST-0001", "no -wal / -shm created next to a database that had none",
              not (app / "slippage" / "slippage.db-wal").exists() and not (app / "slippage" / "slippage.db-shm").exists()
              and not (app / "backtest" / "recorder" / "NIFTY.db-wal").exists())

        arc, st = unpack(out, root / "x")
        print("TC-TRUST-0002 — one archive and a checksum that verifies")
        check("TC-TRUST-0002", "archive written to the output folder", arc is not None and st is not None,
              sorted(p.name for p in out.glob("*")) if out.exists() else r.stdout[-500:])
        if arc is None or st is None:
            return finish()
        check("TC-TRUST-0002", "archive root is a visible scalp-rescue-… folder, never .scalp-app",
              st.name.startswith("scalp-rescue-") and not (st / ".scalp-app").exists(), st.name)
        sha = (out / (arc.name + ".sha256")).read_text().split()[0] if (out / (arc.name + ".sha256")).exists() else ""
        check("TC-TRUST-0002", ".sha256 matches the archive", sha == hashlib.sha256(arc.read_bytes()).hexdigest())
        man = (st / "MANIFEST.sha256").read_text().splitlines() if (st / "MANIFEST.sha256").exists() else []
        bad = [ln for ln in man if hashlib.sha256((st / ln.split("  ", 1)[1]).read_bytes()).hexdigest() != ln.split()[0]]
        files = sorted(str(p.relative_to(st)) for p in st.rglob("*") if p.is_file() and p.name != "MANIFEST.sha256")
        check("TC-TRUST-0002", "MANIFEST lists every file and each hash holds",
              man and not bad and len(man) == len(files), (bad, len(man), len(files)))
        with tarfile.open(arc) as tf:
            names = tf.getnames()
        check("TC-TRUST-0002", "no macOS ._ metadata files in the archive",
              not [n for n in names if os.path.basename(n).startswith("._")], [n for n in names if "/._" in n][:5])
        check("TC-TRUST-0002", "no leftover .part file", not list(out.glob("*.part")))

        print("TC-TRUST-0003 — the trade tables come out whole, rows still in the WAL included")
        adb = st / "db" / "app.db"
        check("TC-TRUST-0003", "db/app.db exists", adb.exists())
        if adb.exists():
            check("TC-TRUST-0003", "vet_trades rows (2, from the WAL)", one(adb, "SELECT count(*) FROM vet_trades")[0] == 2)
            check("TC-TRUST-0003", "order ids kept", one(adb, "SELECT entry_order_id FROM tma2_trades")[0] == OID)
            check("TC-TRUST-0003", "trades, paper_trades, tma_trades copied",
                  {"trades", "paper_trades", "tma_trades"} <= tables(adb), tables(adb))
            note = one(adb, "SELECT note FROM vet_trades WHERE exit_reason='KILL'")[0]
            check("TC-TRUST-0003", "the client id in a row's text is hidden, the rest of the text kept",
                  note == "RMS: <hidden> margin short", note)

        print("TC-TRUST-0004 — no table that can hold a secret leaves the Mac")
        if adb.exists():
            t = tables(adb)
            check("TC-TRUST-0004", "kite_session / app_settings / margin_samples not copied",
                  not ({"kite_session", "app_settings", "margin_samples"} & t), t)
        sdb = st / "db" / "slippage.db"
        check("TC-TRUST-0004", "slippage.db: order_stamps only", sdb.exists() and tables(sdb) == {"order_stamps"},
              tables(sdb) if sdb.exists() else "missing")
        if sdb.exists():
            err = one(sdb, "SELECT error FROM order_stamps")[0]
            check("TC-TRUST-0004", "RMS error text: client id hidden", err == "Insufficient funds for <hidden>", err)

        print("TC-TRUST-0005 — the recorder's config and status tables, never its bars; settings byte-exact")
        md = st / "db" / "recorder_meta.db"
        t = tables(md) if md.exists() else set()
        check("TC-TRUST-0005", "session_config, config_changes, day_status, parity_results copied",
              {"session_config", "config_changes", "day_status", "parity_results"} <= t, t)
        check("TC-TRUST-0005", "backtest_candles_1m and pull_log not copied", not ({"backtest_candles_1m", "pull_log"} & t), t)
        if "session_config" in t:
            cj, ch = one(md, "SELECT config_json, config_hash FROM session_config")
            check("TC-TRUST-0005", "config_json byte-exact (its stored hash still matches)",
                  cj == CFG and hashlib.sha256(cj.encode()).hexdigest()[:16] == ch, cj)
        check("TC-TRUST-0005", "recon.db recon_runs", (st / "db" / "recon.db").exists()
              and "recon_runs" in tables(st / "db" / "recon.db"))

        print("TC-TRUST-0006 — state: the app's own order ids in the window, kill block, carry; never sessions")
        got = sorted(p.name for p in (st / "state").glob("*")) if (st / "state").exists() else []
        check("TC-TRUST-0006", "app_orders in range + vet_kill_block + IC carry only",
              got == ["IC_V2_carry.json", "app_orders_20261120.txt", "vet_kill_block.json"], got)

        print("TC-TRUST-0007 — files that hold keys, tokens or chat ids are never copied; no secret anywhere")
        never = ["zerodha", "angelone", "license", "config", "relay_config.json", "telegram_config.json",
                 "telegram_chat_history.json", "app_settings.json", "setup_state.json", "tma_capture"]
        found = [n for n in never if (st / n).exists()]
        check("TC-TRUST-0007", "none of them in the archive", not found, found)
        blob = b"".join(p.read_bytes() for p in st.rglob("*") if p.is_file())
        blob_l = blob.lower()
        leaked = [x for x in SECRETS if x.lower().encode() in blob_l]
        check("TC-TRUST-0007", "no secret or account value anywhere in the archive (bytes, any case)", not leaked, leaked)

        print("TC-TRUST-0008 — day logs: only 5 Nov to today, token-shaped and account values hidden, order ids kept")
        logs = sorted(p.name for p in (st / "logs").glob("*.log")) if (st / "logs").exists() else []
        check("TC-TRUST-0008", "in-range days only (no backend.log, nothing before 5 Nov or after today)",
              logs == [f"{d}.log" for d in DAYS_IN], logs)
        if logs:
            txt = (st / "logs" / logs[0]).read_text()
            check("TC-TRUST-0008", "bot token, licence, access_token, api_secret, password, Authorization hidden",
                  all(x not in txt for x in (BOT, LIC, ACCESS, "hunter22")) and txt.count("<hidden>") >= 5, txt)
            check("TC-TRUST-0008", "Kite user ids, the client id, the name and the chat id hidden",
                  all(x not in txt for x in ("AB1234", CLIENT, PNAME, CHAT)), txt)
            check("TC-TRUST-0008", "order id and symbol kept", OID in txt and SYM in txt, txt)

        print("TC-TRUST-0009 — captures and settings: in-range days, strategies (and their backups), VERSION")
        for d in ("vet_capture", "tma2_capture"):
            got = sorted(p.name for p in (st / d).glob("*")) if (st / d).exists() else []
            check("TC-TRUST-0009", f"{d}: in-range days only", got == [f"{x}.jsonl" for x in DAYS_IN], got)
        check("TC-TRUST-0009", "strategy file and its backup byte-exact",
              (st / "strategies" / "VET_V1.json").read_text() == CFG
              and (st / "strategies" / "VET_V1.json.bak-VET_ED31_20261213").exists())
        check("TC-TRUST-0009", "strategy_config.json, global_config.json (bot token hidden), VERSION, trade_intents",
              (st / "strategy_config.json").exists() and (st / "VERSION").exists()
              and (st / "trade_intents" / "VET_V1.json").exists()
              and '"trade_on": true' in (st / "global_config.json").read_text())

        print("TC-TRUST-0010 — the receipt: row counts against the source, account values, never a value")
        rec = (st / "RECEIPT.txt").read_text() if (st / "RECEIPT.txt").exists() else ""
        check("TC-TRUST-0010", "rows per table with the source count", "db/app.db vet_trades: 2 rows (source 2)" in rec, rec[:900])
        check("TC-TRUST-0010", "account values counted (client id, name, 2 chat ids; a short name under 5 letters is not used)",
              "Account values hidden: 4 kind(s)" in rec, rec[:900])
        check("TC-TRUST-0010", "hidden-spot count > 0", "Hidden spots: 0" not in rec and "Hidden spots:" in rec)
        check("TC-TRUST-0010", "app version read from VERSION", "app version: 12.0.85" in rec, rec[:400])

        print("TC-TRUST-0011 — no perl: no logs; a copy that holds an account value is left out, others kept")
        live_db.close()
        (app / "state" / "vet_kill_block.json").write_text('{"by": "%s"}' % CLIENT)
        out2 = home / "Out2"
        r2 = run_kit(home, app, out2, SCALP_RESCUE_PERL="")
        arc2, st2 = unpack(out2, root / "y")
        check("TC-TRUST-0011", "kit still exits 0", r2.returncode == 0, r2.stdout[-500:] + r2.stderr[-500:])
        check("TC-TRUST-0011", "no logs folder", st2 is not None and not (st2 / "logs").exists())
        check("TC-TRUST-0011", "the state file with the client id is left out, the carry kept",
              st2 is not None and not (st2 / "state" / "vet_kill_block.json").exists()
              and (st2 / "state" / "IC_V2_carry.json").exists())
        check("TC-TRUST-0011", "the tables with the client id are left out, the clean ones kept",
              st2 is not None and (st2 / "db" / "app.db").exists()
              and "vet_trades" not in tables(st2 / "db" / "app.db") and "tma2_trades" in tables(st2 / "db" / "app.db"))
        rec2 = (st2 / "RECEIPT.txt").read_text() if st2 is not None and (st2 / "RECEIPT.txt").exists() else ""
        check("TC-TRUST-0011", "receipt notes both", "no perl" in rec2 and "left out (still held an account value" in rec2,
              rec2[-700:])
        blob2 = b"".join(p.read_bytes() for p in st2.rglob("*") if p.is_file()).lower() if st2 else b""
        check("TC-TRUST-0011", "still no secret or account value anywhere (global_config.json with a bot token left out)",
              not [x for x in SECRETS if x.lower().encode() in blob2] and not (st2 / "global_config.json").exists(),
              [x for x in SECRETS if x.lower().encode() in blob2])

        print("TC-TRUST-0012 — no app folder: a clear message, exit 1, nothing written; Desktop refused: ~/scalp-rescue")
        out3 = home / "Out3"
        r3 = run_kit(home, home / "missing", out3)
        check("TC-TRUST-0012", "exit 1", r3.returncode == 1, r3.returncode)
        check("TC-TRUST-0012", "message names the folder", "No app data folder" in r3.stdout, r3.stdout[-300:])
        check("TC-TRUST-0012", "no archive", not out3.exists() or not any(out3.iterdir()))
        check("TC-TRUST-0012", "temp folder removed", not any((home / "tmp").glob("scalp-rescue.*")),
              list((home / "tmp").glob("*")))
        blocker = home / "NotAFolder"
        blocker.write_text("x")
        r4 = run_kit(home, app, blocker / "Desktop")
        check("TC-TRUST-0012", "an output folder that cannot be made falls back to ~/scalp-rescue",
              r4.returncode == 0 and any((home / "scalp-rescue").glob("scalp-rescue-*.tar.gz")), r4.stdout[-400:])

        print("TC-TRUST-0034 — no Kite profile: the client id and name come from the logs; the receipt lists the kinds")
        check("TC-TRUST-0034", "with a profile, the receipt says where the client id came from and counts 2 chat ids",
              "Kite client id: found (the Kite profile)" in rec and "account name: found" in rec
              and "Telegram chat ids: 2" in rec, rec[:1200])
        h5, st5, r5 = fresh_run(root, "h5", no_profile=True, backend_lines=(
            f"[ZERODHA] Connected as {PNAME}\n", f"Kite RMS: Margin exceeds for entity account-{CLIENT} across exchange\n"))
        check("TC-TRUST-0034", "kit exits 0", r5.returncode == 0, r5.stdout[-600:])
        rec5 = (st5 / "RECEIPT.txt").read_text() if st5 else ""
        check("TC-TRUST-0034", "receipt: client id found in the day logs, name found",
              "Kite client id: found (the day logs" in rec5 and "account name: found" in rec5, rec5[:1200])
        check("TC-TRUST-0034", "neither the client id nor the name is anywhere in the archive",
              st5 is not None and not leaks(st5, (CLIENT, PNAME)), leaks(st5, (CLIENT, PNAME)) if st5 else "no archive")
        if st5 is not None:
            n5 = one(st5 / "db" / "app.db", "SELECT note FROM vet_trades WHERE exit_reason='KILL'")[0]
            check("TC-TRUST-0034", "the row's text keeps everything but the client id", n5 == "RMS: <hidden> margin short", n5)

        print("TC-TRUST-0035 — no client id anywhere (no profile, nothing in the logs, nobody to ask): client-id shapes hidden")
        h6, st6, r6 = fresh_run(root, "h6", no_profile=True, day_lines=(
            f"[KITE] order {OID} by {CLIENT} placed\n", f"[VET] SELL {SYM} qty 65 order {OID} filled 101.5\n"))
        rec6 = (st6 / "RECEIPT.txt").read_text() if st6 else ""
        check("TC-TRUST-0035", "kit exits 0 and the receipt says NOT FOUND",
              r6.returncode == 0 and "Kite client id: NOT FOUND" in rec6 and "every word shaped like a client id" in rec6, rec6[:1500])
        check("TC-TRUST-0035", "the client id is nowhere in the archive",
              st6 is not None and not leaks(st6, (CLIENT,)), leaks(st6, (CLIENT,)) if st6 else "no archive")
        if st6 is not None:
            lg6 = (st6 / "logs" / "2026-11-20.log").read_text()
            check("TC-TRUST-0035", "symbols and order ids are kept", SYM in lg6 and OID in lg6
                  and one(st6 / "db" / "app.db", "SELECT entry_order_id FROM tma2_trades")[0] == OID, lg6)
            check("TC-TRUST-0035", "strategy settings still byte-exact", (st6 / "strategies" / "VET_V1.json").read_text() == CFG)

        print("TC-TRUST-0036 — values behind escapes, a quoted name, a non-ASCII name and a number column: all hidden, rows whole")
        h7, st7, r7 = fresh_run(root, "h7", escapes=True)
        rec7 = (st7 / "RECEIPT.txt").read_text() if st7 else ""
        check("TC-TRUST-0036", "kit exits 0, nothing left out or failed",
              r7.returncode == 0 and "left out" not in rec7 and "FAILED" not in rec7, rec7[-900:])
        bad7 = leaks(st7, ESC_VALUES) if st7 else ["no archive"]
        check("TC-TRUST-0036", "client id, both names (raw, \\u-escaped, quoted) and the chat id are nowhere", not bad7, bad7)
        if st7 is not None:
            adb7 = st7 / "db" / "app.db"
            check("TC-TRUST-0036", "vet_trades whole: 5 rows (source 5)", "db/app.db vet_trades: 5 rows (source 5)" in rec7, rec7[:900])
            notes7 = [r[0] for r in rows(adb7, "SELECT note FROM vet_trades ORDER BY id")]
            check("TC-TRUST-0036", "a multi-line cell keeps its lines, only the values hidden",
                  notes7[2] == "Kite RMS rejection:\n<hidden> margin\n<hidden>", notes7)
            check("TC-TRUST-0036", "tab-separated chat id and the apostrophe name hidden",
                  notes7[3] == "tab\t<hidden>\tend" and notes7[4] == "by <hidden> ok", notes7)
            chats7 = [r[0] for r in rows(adb7, "SELECT chat FROM vet_trades ORDER BY id")]
            check("TC-TRUST-0036", "the chat id in a number column becomes '<hidden>', the other numbers stay",
                  chats7 == [None, 65, "<hidden>", 65, 65], chats7)

        print("TC-TRUST-0037 — log rules: quoted Authorization, totp_secret, kite_access_token, JWT, Kite RMS text")
        if st7 is not None:
            lg7 = (st7 / "logs" / "2026-11-20.log").read_text()
            gone = [x for x in ("ACCESSTOKENVALUE1abcdef", "JBSWY3DPEHPK3PXPSECRET1", "ACCESSTOKENVALUE2abcdef",
                                "eyJhbGciOiJIUzI1NiJ9", "kiteapikey1") if x in lg7]
            check("TC-TRUST-0037", "every token value hidden", not gone, gone)
            check("TC-TRUST-0037", "instrument tokens and order ids kept", '"instrument_token": 256265' in lg7
                  and "[WS][FUT_TICK] token=13368834" in lg7 and "(token=13368834)" in lg7 and OID in lg7, lg7)
            check("TC-TRUST-0037", "an all-digit api_key or TOTP is still hidden", "12345678" not in lg7 and "654321" not in lg7, lg7)

        print("TC-TRUST-0038 — shasum broken and no perl: the checksums still come out (openssl) and verify")
        stub = root / "stub"
        stub.mkdir()
        (stub / "shasum").write_text("#!/bin/sh\necho 'bad interpreter' >&2\nexit 126\n")
        (stub / "shasum").chmod(0o755)
        h8 = root / "h8"
        h8.mkdir()
        app8, db8 = make_app(h8)
        db8.close()
        out8 = h8 / "Desktop"
        r8 = run_kit(h8, app8, out8, SCALP_RESCUE_PERL="", PATH=f"{stub}:{os.environ.get('PATH', '/usr/bin:/bin')}")
        arc8, st8 = unpack(out8, root / "x8")
        check("TC-TRUST-0038", "kit exits 0 with an archive", r8.returncode == 0 and arc8 is not None, r8.stdout[-600:])
        if arc8 is not None and st8 is not None:
            sha8 = (out8 / (arc8.name + ".sha256")).read_text().split()
            check("TC-TRUST-0038", ".sha256 matches the archive and names it",
                  sha8 == [hashlib.sha256(arc8.read_bytes()).hexdigest(), arc8.name], sha8)
            man8 = (st8 / "MANIFEST.sha256").read_text().splitlines()
            bad8 = [ln for ln in man8 if hashlib.sha256((st8 / ln.split("  ", 1)[1]).read_bytes()).hexdigest() != ln.split()[0]]
            check("TC-TRUST-0038", "MANIFEST holds", man8 and not bad8, bad8)

        print("TC-TRUST-0039 — a -wal with no -shm next to it: read from a temp copy, nothing appears in the app folder")
        h9 = root / "h9"
        h9.mkdir()
        app9, db9 = make_app(h9)
        db9.close()
        wdb = app9 / "data" / "app.db"
        subprocess.run([sys.executable, "-c", (
            "import sqlite3,os,sys\n"
            "c=sqlite3.connect(sys.argv[1]); c.execute('PRAGMA journal_mode=WAL'); c.execute('PRAGMA wal_autocheckpoint=0')\n"
            "c.execute(\"INSERT INTO vet_trades (tradingsymbol, mode, exit_reason) VALUES ('X','LIVE','EOD')\"); c.commit()\n"
            "os._exit(0)"), str(wdb)], check=True)
        (app9 / "data" / "app.db-shm").unlink(missing_ok=True)
        before9 = tree_state(app9)
        out9 = h9 / "Desktop"
        r9 = run_kit(h9, app9, out9)
        after9 = tree_state(app9)
        check("TC-TRUST-0039", "the -wal was there and the -shm was not", (app9 / "data" / "app.db-wal").exists()
              and "data/app.db-shm" not in before9, sorted(before9)[:8])
        check("TC-TRUST-0039", "no file appears or changes in the app folder", before9 == after9, set(before9) ^ set(after9))
        arc9, st9 = unpack(out9, root / "x9")
        check("TC-TRUST-0039", "the copy holds the row still in the -wal", r9.returncode == 0 and st9 is not None
              and one(st9 / "db" / "app.db", "SELECT count(*) FROM vet_trades")[0] == 3, r9.stdout[-500:])
    finally:
        shutil.rmtree(root, ignore_errors=True)
    return finish()


def finish():
    print(f"\n{PASSES[0]} passed, {len(FAILS)} failed")
    for f in FAILS:
        print("  FAILED:", f)
    return 1 if FAILS else 0


if __name__ == "__main__":
    sys.exit(main())
