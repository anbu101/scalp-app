# backend/app/trust/test_trust_mirror.py — ── TRUST_MIRROR_20261217 ── (TD-276) TC-TRUST-0061…0066
#   cd backend && PYTHONPATH=$PWD python3 app/trust/test_trust_mirror.py
import io
import json
import os
import sys
import tarfile
import tempfile
from pathlib import Path

FAILS, PASSES = [], [0]


def check(name, cond, detail=""):
    if cond:
        PASSES[0] += 1
        print(f"  PASS  {name}")
    else:
        FAILS.append(name)
        print(f"  FAIL  {name}  [{str(detail)[:400]}]")


TMP = tempfile.mkdtemp(prefix="trust_mirror_")
os.environ["HOME"] = TMP

from app.trust import trust_mirror as TM                 # noqa: E402
from app.license import license_client as LC             # noqa: E402

check("throw-away HOME", str(TM.root()).startswith(TMP))
SID, SID2 = "a" * 16, "b" * 16


def archive(files: dict, links=()) -> bytes:
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as t:
        d = tarfile.TarInfo(".scalp-app"); d.type = tarfile.DIRTYPE; d.mode = 0o700   # noqa: E702
        for name, body in files.items():
            b = body.encode()
            ti = tarfile.TarInfo(name if name.startswith(("/", "..")) else f".scalp-app/{name}")
            ti.size = len(b)
            t.addfile(ti, io.BytesIO(b))
        for name, target in links:
            ti = tarfile.TarInfo(f".scalp-app/{name}"); ti.type = tarfile.SYMTYPE; ti.linkname = target   # noqa: E702
            t.addfile(ti)
    return buf.getvalue()


GOOD = {"data/app.db": "trades-1", "slippage/slippage.db": "stamps", "slippage/raw/2026-12-17.json": "{}",
        "exports/trust_config.json": "{}", "VERSION": "app=12.0.90"}
STATE = {"sources": [{"id": SID, "label": "Dhivakar VPS", "latest_at": 1000.0, "latest_size": 10}],
         "body": archive(GOOD), "lists": 0, "fetches": 0, "fail": None}


def fake_list():
    STATE["lists"] += 1
    if STATE["fail"] == "list":
        raise TM.MirrorError("HTTP 403: an admin licence on its own machine is required")
    return [dict(s) for s in STATE["sources"]]


def fake_fetch(source, dest):
    STATE["fetches"] += 1
    if STATE["fail"] == "fetch":
        raise TM.MirrorError("HTTP 429: 6 mirror pulls a day; try again tomorrow")
    Path(dest).write_bytes(STATE["body"])
    return len(STATE["body"])


TM.http_list, TM.http_fetch = fake_list, fake_fetch


def held(name, sid=SID):
    p = TM.root() / sid / "tree" / ".scalp-app" / name
    return p.read_text() if p.exists() else None


# ── TC-TRUST-0061: standard licence ──
TM.is_admin = lambda: False
r = TM.pull()
check("TC-TRUST-0061 standard licence: nothing is asked of the droplet, nothing written",
      r["state"] == "off" and STATE["lists"] == 0 and not TM.root().exists(), r)
TM.is_admin = lambda: True

# ── TC-TRUST-0062: the first pull ──
r = TM.pull(now=5000)
check("TC-TRUST-0062 the first pull unpacks the mirror under trust/mirror/<id>/tree",
      r["state"] == "pulled" and r["files"] == 5 and held("data/app.db") == "trades-1" and held("VERSION") == "app=12.0.90"
      and held("slippage/raw/2026-12-17.json") == "{}" and TM.tree(SID) == TM.root() / SID / "tree" / ".scalp-app", r)
m = TM.read_meta(SID)
check("TC-TRUST-0062 what was pulled is recorded", m["latest_at"] == 1000.0 and m["pulled_at"] == 5000
      and m["label"] == "Dhivakar VPS" and m["bytes"] == len(STATE["body"]), m)
check("TC-TRUST-0062 files are owner-only and no working folder is left",
      oct((TM.root() / SID / "tree" / ".scalp-app" / "data" / "app.db").stat().st_mode & 0o777) == "0o600"
      and not (TM.root() / SID / ".incoming").exists() and not (TM.root() / SID / ".tree.old").exists())

# ── TC-TRUST-0063: nothing new, then a new backup ──
r = TM.pull()
check("TC-TRUST-0063 the same backup again is not downloaded (no pull spent)", r["state"] == "current" and STATE["fetches"] == 1, r)
STATE["sources"][0]["latest_at"] = 2000.0
STATE["body"] = archive({**{k: v for k, v in GOOD.items() if k != "VERSION"}, "data/app.db": "trades-2"})
r = TM.pull()
check("TC-TRUST-0063 a newer backup replaces the copy whole (a file gone from the backup is gone here)",
      r["state"] == "pulled" and held("data/app.db") == "trades-2" and held("VERSION") is None and STATE["fetches"] == 2, r)

# ── TC-TRUST-0064: a failed pull leaves the copy held ──
STATE["sources"][0]["latest_at"] = 3000.0
for why in ("fetch", "list"):
    STATE["fail"] = why
    r = TM.pull()
    check(f"TC-TRUST-0064 {why} refused: failed with the droplet's reason, the copy held is untouched",
          r["state"] == "failed" and ("429" in r["message"] or "403" in r["message"]) and held("data/app.db") == "trades-2"
          and TM.read_meta(SID)["latest_at"] == 2000.0 and not (TM.root() / SID / ".incoming").exists(), r)
STATE["fail"] = None

# ── TC-TRUST-0065: a mirror with anything unexpected is refused whole ──
outside = Path(TMP) / "escaped.txt"
BAD = {"a member outside the allow-list": archive({**GOOD, "license/license_key.txt": "SCLP"}),
       "a settings file": archive({**GOOD, "app_settings.json": "{}"}),
       "a path that climbs out": archive({**GOOD, "../../escaped.txt": "x"}),
       "an absolute path": archive({**GOOD, str(outside): "x"}),
       "a link": archive(GOOD, links=[("data/link", str(outside))]),
       "not an archive": b"hello",
       "an empty archive": archive({})}
for name, body in BAD.items():
    STATE["body"] = body
    STATE["sources"][0]["latest_at"] += 1
    r = TM.pull()
    check(f"TC-TRUST-0065 {name}: refused, nothing of it kept, the copy held is untouched",
          r["state"] == "failed" and held("data/app.db") == "trades-2" and held("license/license_key.txt") is None
          and held("app_settings.json") is None and not outside.exists() and not (TM.root() / SID / ".incoming").exists(), r)

# ── TC-TRUST-0066: which backup, and how it is asked for ──
STATE["body"] = archive(GOOD)
STATE["sources"] = [{"id": SID, "label": "Dhivakar VPS", "latest_at": 9000.0}, {"id": SID2, "label": "Second VPS", "latest_at": 9000.0}]
r = TM.pull()
check("TC-TRUST-0066 several backups offered and none chosen: failed, naming them", r["state"] == "failed" and SID2 in r["message"], r)
TM.settings_path().write_text(json.dumps({"mirror_source": SID2}))
r = TM.pull()
check("TC-TRUST-0066 trust/settings.json picks the backup", r["state"] == "pulled" and r["id"] == SID2 and held("data/app.db", SID2) == "trades-1", r)
check("TC-TRUST-0066 a backup that is not offered is refused", TM.pull(source="c" * 16)["state"] == "failed")
STATE["sources"] = []
TM.settings_path().unlink()
check("TC-TRUST-0066 nothing offered: failed, saying consent is recorded on the droplet",
      "consent" in TM.pull().get("message", ""))
LC._read_text = lambda p: "SCLP-TEST-TEST-TEST"
import app.license.machine_id as MID                      # noqa: E402
MID.device_ids = lambda: {"machine_id": "m" * 64, "legacy_machine_id": "x"}
h = TM._creds()
check("TC-TRUST-0066 the request carries the licence key and the bound machine, nothing else of this Mac",
      h == {"X-Scalp-Key": "SCLP-TEST-TEST-TEST", "X-Scalp-Machine": "m" * 64, "User-Agent": "scalp-trust-mirror"}, h)
old = LC.LICENSE_SERVER_URL
LC.LICENSE_SERVER_URL = "http://139.59.8.202:9100"
try:
    TM._base()
    ok = False
except TM.MirrorError:
    ok = True
LC.LICENSE_SERVER_URL = old
check("TC-TRUST-0066 a plain-HTTP licence server is refused; the default is HTTPS", ok and TM._base().startswith("https://"))

import shutil                                            # noqa: E402
shutil.rmtree(TMP, ignore_errors=True)
print(f"\n{PASSES[0]} passed, {len(FAILS)} failed")
for x in FAILS:
    print("  FAILED:", x)
sys.exit(1 if FAILS else 0)
