#!/usr/bin/env python3
# =====================================================================
#  apply_bell_to_portal.py  —  fence BELL_TO_PORTAL_20261201   (on main 6d13d866)   DEF-125, TD-144
#  1 Dec 2026, Dhivakar 09:18: IC_V2 L1's stop GTT failed ("IC_GTT_FAIL",
#  severity error). The app's bell rang; the Fleet Monitor (and its Telegram
#  relay) never heard of it. Only notify_critical / order-rejected / system
#  alerts were shipped: 34 error-level in-app alerts (GTT failures, dead
#  entries, partial fills, relay down, kill ...) stayed on the machine.
#  Now every LIVE error / critical in-app alert also ships as a CRITICAL:
#    * one event, one row: with a notify_critical for the same strategy within
#      3 s (either order) only notify_critical's row ships;
#    * the same (code, strategy, symbol) at most once per 10 min;
#    * mode paper, or a strategy set to PAPER, stays home.
#  App only: the portal and its relay already take a CRITICAL as sent.
#
#   backend/app/event_bus/inapp_events.py   record_alert → tap.bell (after the
#                                           licence gate; never raises)
#   backend/app/monitor/tap.py              bell() + pairing with CRITICAL
#   backend/app/monitor/outbox.py           discard(seq): take back an unsent row
#   tests: backend/app/monitor/test_monitor_bell.py   TC-MON-0035…0042 (new)
#
#  Run ONLY this script:  cd ~/dev/scalp-app && python3 apply_bell_to_portal.py
#  Options: --repo PATH  --skip-tests  --allow-dirty  --rollback
# =====================================================================
import base64, hashlib, json, os, py_compile, shutil, subprocess, sys, tempfile, zlib

FENCE = "BELL_TO_PORTAL_20261201"
ITEMS = json.loads(r'''[{"path": "backend/app/monitor/outbox.py", "orig": "09cf04de2e4e761a36f720a02bedb225859b1ef63b62284bb2186cb3dae5728b", "new": "67a0c7666e786026b1a11a0bdbf06d45605972d328316991ff3ff632551e6ec1", "blob": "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"}, {"path": "backend/app/monitor/tap.py", "orig": "3af5cdffb76c0dcdeadc0dbdb0c8115467d5a3292eb738ae6931e53dec4bef28", "new": "88dd0b398ddd745d5165a91daaf8f1517eb3b41c5d3a02fa644d5cab0f397706", "blob": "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"}, {"path": "backend/app/event_bus/inapp_events.py", "orig": "10595b9fd5486fd75331e4798f06659b443fed06f0d24db9565e1b1f6da86f74", "new": "e461fdeb8a4160fa34d3596a48692c05063f864d38d05a0faa57b6a41064f0ce", "blob": "eNrNW+9u20iS/66naDAfhpqVZDuLW2A14znIsewVVrENSUlmYBiattiSuKZILZuMo8sa2E/3AId9wnmS+1V1k2xKdOIM7g4XDBKJ6i52/f9VdY3nea3RVXdwcyOG74dXM3H2btq6kdm6L+R2e6Q+qjib3+f6KIzxfc7fdW+7a7UGIgvjXUdk61TJoKvlUnVEGHc3apOkO5GG8Urc58ulSkWyFKlaYKfIUhkoYaiIZZJit2phE2gLmQdhcpQlUmciTrJwGS5kFiax0DudqU1PXCXi/KyD34T6lKk0lpEI1FbFgYoXodK9Vmu2VrokL1NFr03SQAVCZvQqMR28HYqFjCKhw0xpPMMPyxArZypSq1RuWu6rtfBp1zLJU3Ok3fx7sczjhfkxjFlIchseZXb7HF8gnnZH6KSFg0ASGkxnarUT/tnZ/P1JR9A/rzti+mYwvuEH9hOe/WWAB20h40DcJ9labJJA6ZY/Hr0fij+Im8HNcNJmxhYJaBNfeZZscFbiaQcJDMbDyWzabwn8GeF4QRCyDLNElJzUlOBD6cPJ0ezmaDo+Gv48mrU7vBI6h6DSFIJlYslWpSwTSJ1fsqdF4cVKBZB6luEx1nnYrgsRS5FrGMIm1xlTgzDFWn5UdK5lCG4hSiISJSvdh9b+phaZCo4CWJYAOTpFR2xlmoV4/TKMIi3odbAxJreRcY4fJOulIy5nM7GN5EJtyOaWMozylAiQWGkzLHejkhyGLIzFpCEEQqZIxNhGloqEi/WLPNVJ+oORXprE4C7AAWF0KfGmNuIxhKKk0KTtMNsxDT+Ml4k4Eo8yjckRjoRK0ySFbLFwnaSwxjCLlDmSFBultVzZrw9KbS1pMjCmB+HrUJNkycUgVk1KrXkJ+RdE7Etxr8CiPdW9DFaqDcMgKoNI4c1Wb6TcHXuvIn9KJUSjokAb26E/BUeiLzzixxP/EJ7liD8zTx6xG6ilzKOs+rldUlnAhPlDv+R9IxfrMIbE5aojVG/VE975cHA+hylOfvE6wrsZTGajwXh+MRqPvZKSlZKhtM6h9C6FHnlPgoS+IZlhvIpCvUZc0Is03JJgDOuzRuOPFNsg24DUCDCxIseFPCBsDmAKVhrSvtC4AXx/LeOVCiDS4fnlsDubjC4vh5PhufGKqfBNzJlLEvY8iRcK2l/gTanzqG2kPE025MqxcVITstRHGeUIGIGAUiU8ItkK/z5NHqDcINRYHcM5xGKtFg9YxDGGiS3VI1RG1GDqqYrkDuEjDjP45zaJIrDTgeQ/daNEa7HCG7CoW5DBuypKOlzBzds9cRFyGHc5KlcWByXbe0zyKBAX4+vrcxM8CgtkcvRES3BqFdgTByLy2xyFNahHO3oF7ZlNBlfT0Wx0fQWjNwGM6fE2nFlnxATFHylWITQK19kZH9L5dgtyFH9SpAgJXeeIStGBInxjqFirMhurQARhf7c1MZUOQ8clljsC7woQTnZtihyhhjwfOMQpcyhjI56Cz3URtFYritGeQOBcK4qSMhZeBOlFzq/WN4ef5GYbKTIfR3PtyhtfCUpb/KsWQfIYC58OqALLoQpw2Md1CBr0q7PzUNoek5nTOnK3yXA8+GV+fv3hyuuUuw7/eAMcgNJpWhyD7JW2id/++S/zC8WVmKI7PHOxNsbAttv7Iuki1JzamNJ22DYCsTpwwtOBKl2u2gevgPzSjdFVjHjHQury7kZB+VYq725IQtcV1wipiweyU0QwMOUcnWNku9Uavb25nswGV7N+QZHDDWw81MLq7Gx4cT0ZGjO30IFSE0VwdkkOQw444nyE7cucbBIZ0wKfjMBVjUoBN44IOxyxtSHLrlYRIaSRobbJObrRcZDR0oSPpBUSLLaC/v1ODLBsqjJaB5BgwQ9DNHHUsl8ZqyGnKTCeLkwUcfOkQWRV2qQwpMXlcCYYM5UAU/+7XILz0x/D4CebpCkWuIAQL2ixRcWIcrwJxN+8m0yvJ2I6fAthj95MDVq7DzPjyPQh19YR+A3zMBA/imN8/e0//wsHuXo3uhrS2/AGOlxPTFSWp5RZWc2AIx3xN4AWZgtQAIk/azbjCJLDOrzAKA7mGZJ64A6QLCmPci6DiV79QD+d0onoQPbl5Oc2QXEWpzXl8l6VzxLEXM6uWcr+L36tmATNXymleRVzXk+c5ZkFd4TLTazPgKq0UJstEj2EFklKcYX5ObKBLdPptOUUbzk97jicWmoJodJjE4VRUUx+QSy+1+rvOQnD0ukyVME6xo3OCRErJN5Om20iirAUBhmkyXZrsh2JhcKN1QjkCSFQ+onJEQUSv9wqcdwT7zTZePeExFCkDn5Xl4+hCabGcA4TwyVFrKigCKc6NskfmDR8QHiPkQk4ihc69FA5tcLNlsEc10CERosHAJgt2P1GUCIhVzPPx8AVHXEeLvD39dbA6Q75Wav1SvwVwM9Rj9AbsoSC1z0vMjnYyfkscU6fDMRbr4qay9Zs4t+OyeG3JNEd4W4jr02oKetSzs4eFXIok++15m8HP8+5JJyKU+xtteZRgsB3WjHbG+MBEqitCvvM3S0xd4dlt3c4wm//+if+E28mSOMocuaMkeaT63ez0dXl/PXx6z8d//n4z8WyiDzdBjxTY5AcCfyWUQ00fc8DeVMUdh+B3JGMx5S9bVQC8ON6CKxRLilKnxKTAPiDSpDkwI1dwjekn/2aUEbE5K6eEtrGfiAcOqlNPcQ48XyLI3bEMkoks//5qdVqARZbLdjF9P4w9gtu4ER9wfusEvuGQFt0f0IBmEQmdsHUZmmuRLiEkusCIvTjUEPBoaui98fKNlZJjwyW4Vi6q5IoBxjWbL8W1zKwUOeyt1KZe3DCQp6TqE14wMaQNcFgmm3SJyX26C8IsCvAXHku3qw+LdQ2AwCif+AR/X2SFzLSqjWnrE3vPRUn5C0DFHvwzjrWMjCMIJymSoigHHyWkKdE5PIKrVoE2SlxInvLAU4EOoNtXeaSpYmkSDGckBfJC1ZAqON5r5B8QF7UJxcnAyHLANLEz8TCexmFNqZRnFAmsD2QNAD7UZMgn27zdIuPewXoRpoSUVMFDUo6ySFOkyvh6u/ih5jOaYgSSkM5E1G7JApN38AvSVGCsuUb6kT2+Dn3BHBUjz949unshpSCp7Ob4tF0bB9Nx8Uj6iHwI/pQPDTGiof8wWM45nYUDpsHJqawmEzZanFWCIbIDNlpUTNlsmhC4Bv2IBWh4pKZ49Fgazp8Px9dXVzb0zJS44cfBpMrhCJ6WJSu/Hw4mQBZ8GKDSCtvrgCdMV9ukZGkjSvbPFh3cKJjAbDebe7h2PtPEcf6ZUooTIULUtPhSAJV7iEl2n3UHNnNt2m4cLeXUagigJI2e8m6bRx9eUGBd7902kXyFW5MIfjcEg5/9LEMf6Z9sSXMSyHQuowJ7E6nsSeuOKmlMtTWm+rtPGpAmcTHFO/hsw9MhNoCRGeLUo3BDyV81jzFM/0IY0oelYu+DGxR4WqdUWcK9W1G5Q85W9kkQOxz2g1cNCqT5bjvYlpFZZvlyKC5o0I8ptOXaxN73KbbDw1tjKLU3rDkejXJraLkHl5WhNCXpwH1kRLB5wPI64WB16++FoQPSzwv0+5CJxU0rK1cifb41Veba3qI1ipt3Oo4nNcXB2mqaQf7YXE48+35xXDPig/61rCIfLRa5NNXJsju2u6RATUf3nFi7He+Na0t/ZheVX1rWApXdmSPb4drbHDtMm40/T/hc+bmtm7NeBukYi3XvKUyZGwlGk2sLuoyWlgZPbfceoLd4RcdwOYdT7VvJV74AwGG2i8WEUuOJzCzrF37HTALz25dc0RsOhVOKutXAvwmiHvAYR1j3fJ7XVu+o6jIT+FId6267mZpuCmiIEcVB7TvcwTY71vG2ygnnZX9g0MBJhRCuu3Xd3bdnXdfwW+vxBkqxa5aLhNuHNINRWmOUpvsbuVnxAaqo9l4+JYEfTmYDVl+J8evT8TZ8HJ0ZRf/b/9HmANlH3A7xd7y5sJWTKjmTTFhWn4uBA9NMzBMze4FteIUgUsCxGG8iHKYu088dU+Ou69PqJEdJ8DzwSYkYA80A7qrxFTp3GkEtDK3Q3/sgw7stZssu4HcCf134FKFb0ukDWodZooT3jEqOM39ZB/6WkQAj4HHB4YLv4Lkv6fuhhshD/5QL8Kpr8z3NQCl3U8YLYv4dsVgfYM2dypz9q+5RUmXL4T04n4hPSrpCaEZYi/5YzA9ZWbTEqeSlXJ1IWMC3m17NCNJ73sPabS8eCtVKQ5Z4RSPzFsUjU2iMKxQh+Bj8sCNZ0uYmzuErF/My5qaNrJU0Q8cwcsrKuB6IOC0ZCbeUbm4EgoFkGjWU9EZ8bncygNQo85krWhGMVI61GD8YfALlfQoAP6DpJL5ny3E7SA8WzF4T1TWI/rRPQFwAaqroLGIIUxsw5e1iqCxujWZYa+u1VzNYUVDXdkjjL/1y5zfsnGMzA37DopEKpCLNUzRSUZelX3pSm1fGM/TqmEkbucgZ/SsORU9Hft1ztcR1eVZFRFOhV9b03Oi3JTO9/mpzdW1V22yhfVXa2OXbRZNSeH5pRbLErBjSR3I2oQ0ElVF7ql4C/lWGJdEaGUYOE++rBksNbFQHJhXq8rP9V96MoBRhUGVpWt6qemmHFjosS8YCmmhqkdYhJqXv9RI7P3mL73b0dXg5ubutjCXO8grDJ5qwb+8aAo4+HqtLzn/0rO8Z3R3ZMPXd1ocqP3Lqi/T50GP5MXZdHh1/n+US21GrVXPppvmVIpl3VwWhlUlXZabpvh1ivbfWWo3ldLPVJxvnJbCY0p4MWXfcFsXxhB63L3VBjJ3NzKWZHZVD8KEk4SuwBHQI5O06Oaao7W5Be+3nrmJci/HW89Y1mfD7BMExj12M0FhS+Ay33Aqhkc9R2f/Hq7jive0gCInz27nM5yafzos6VNb/hje3PKcr5cRHs0tAXd6w8y5IqOj51o1XxYnqTWf8u684d68XgRT0HhBhn6xD+0hehuAv5AMnTxYd2bjw18J+OTxXz06X+tbNFFiFweFFbfd+00svoGuypvOfhpj9bustJpVXs1qkOrpr87BOMlp8aFTmxE5XdRW20hwWozG8A/t36XIs+F4PJ9dz/lWdmwU+Pq4UKDg4ap9HHiY9YtZiuKGR27pYmm+yfhNEPVFpACA39plfqCCnICZXEkC9vu3E1WgB4kepRQuhjvVLFApJlG3Ice52i+wmYbQa7yIVz2onRNs/z9F49r1hxmRaGj1F0Fk756GyqeL0WQ6a4grRez4Fbz/yjeY8TfMi2CTc49v+4ETezXq3NKYooWuY+Qiy3mShG61A3NHDSnFJiK3OyZ307bQXKLSJgdX+MWthZ2Rq42/FKNd77Rp2VDY61ah0ImP2rkGC3X8XUZXTRC+A7wOp4z8Lc8GtIuBIjN3Yl2Bn5cTRX41TVQSLGeFiomihixwEKP3mpLlJUt/v6VBtzsEJN2LloO85OKj+jRI/S7oh+ouqNafcYgzDiX9Ow0Osj5Bo4R2gtBeDTXm8Wf8uyEe1pPqMyG4MdtWUaEJgb/wqs1EjCbTZ099BixNaIaKu/N1PyU1WeO7Gv48E8nCDFIAU/HsCt3VFGZKFXU142ViZ0+8IRjFmNkZxhI+Tw5am6WnbLJ0q2dsNd+2hXV1RgSmncKTXr09IDKVSx5FXRSjF2RedGA2MXYW2vU7TbVmQ+RcMnXs6EXRO9RWEYZUXRWNF8Uc3ThQmamV6CB++FWMaZtg0vt23qzdNLjitxscq8bySTe4Pk63DD813xI9h9jJaBssEEr+QHwQFmaqHWPfGjBvbO+LCWzKzEzEwHiMuj+YOdq9Tdwv38hswe0Z2m4HWQ948BAgKT72bWmHFwyvz3nIlMaZCof+TpeR9GibJsswsy5ALSYeUGdfMKNrdv639z8ZTA2DZDCVUJ81YpaCX++aU4/qcBvlpAcyjduH6rNLiwN5z0wh0Rmt0tt3/cZo2OxL3+BJK6jHNLPnPC3lFzNTfRoyhXF1T9i0aKRjP759fTqL5pBzbRvyzw6EGUMIPkrm35kLa5hUI2S5UnFOPb1qUqp/OKG25v9pgGYTvzarZmec6sfSfAFPtwijoBolgrS1zeJxphupxeqxmG3lEM2AmYcuCgutT7oRQ3GSbsphq34RC6xUqRm1yHiOqaRcTb+5Gmm6tbRiPy0vMLond7d0XXlHlmYfmobqccst3lyx9/cuWi6qKTiqSovAWWmAJ/wqaX5XH/Xbi3mfzc0SXYze3nWAeouBOjwwn5+qkxkhnIpbg++UaZ0ZLuiiyvJWmeCdg05GS3eeLLRjfh3+XwyajiseWXEGLpupZYcaa2In4wceaMussSXiuLcn/TkAEY5ceMCe2IuDtp4XCzPdKBki/fTfM2OoNg=="}, {"path": "backend/app/monitor/test_monitor_bell.py", "orig": null, "new": "716de1ed8a478fcafc654395a624ebf9daff4a85e70ce6f8a5661473f371b566", "blob": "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"}]''')
BUILD_COPIES = {"backend/": "desktop/src-tauri/backend/", "frontend/": "desktop/src-tauri/frontend/"}
TESTS = [["backend", "app/monitor/test_monitor_bell.py"], ["backend", "app/monitor/test_monitor_ship.py"]]   # [where, path]: 'backend' = run from backend/, 'root' = from the repo root


def sha(b):
    return hashlib.sha256(b).hexdigest()


def say(m):
    print(m, flush=True)


def die(m):
    say(f"\n✗ ABORTED — {m}\n  Nothing was changed.")
    sys.exit(1)


args = sys.argv[1:]
repo = os.path.abspath(os.path.expanduser(args[args.index("--repo") + 1])) if "--repo" in args else os.getcwd()
if not os.path.isdir(os.path.join(repo, "backend", "app")):
    alt = os.path.expanduser("~/dev/scalp-app")
    if os.path.isdir(os.path.join(alt, "backend", "app")):
        repo = alt
    else:
        die(f"{repo} is not the scalp-app repo (no backend/app) — pass --repo PATH")
say(f"repo: {repo}\nfence: {FENCE}")

# ── parent fences: the code this patches ─────────────────────────────
PARENTS = {"backend/app/monitor/tap.py": ["FLEET_MONITOR_20261127"],
           "backend/app/monitor/outbox.py": ["FLEET_MONITOR_20261127"],
           "backend/app/event_bus/inapp_events.py": ["ALERT_ENTITLEMENT_GATE_20261021"]}
if "--rollback" not in args:
    for _rel, _fs in PARENTS.items():
        _pf = os.path.join(repo, _rel)
        _txt = open(_pf, encoding="utf-8").read() if os.path.exists(_pf) else ""
        _miss = [f for f in _fs if f not in _txt]
        if _miss:
            die(f"{_rel} lacks {', '.join(_miss)} — pull the latest main first")


def refresh_master():
    """MASTER_SUITE.md and REPO_MAP.md follow the suites on disk (a new uitest file)."""
    for gen, a_, name in (("scripts/regression/master_suite.py", ["refresh"], "MASTER_SUITE.md"),
                          ("scripts/gen_repo_map.py", [], "REPO_MAP.md")):
        g = os.path.join(repo, gen)
        if not os.path.exists(g):
            continue
        r = subprocess.run([sys.executable, g] + a_, cwd=repo, capture_output=True, text=True, timeout=300)
        msg = ((r.stdout or "") + (r.stderr or "")).strip().splitlines()
        say("  " + (msg[-1] if msg else f"{name} refreshed") if r.returncode == 0
            else f"  !! {name} refresh failed — pre-commit will refresh it")


def targets():
    """(item, absolute path, is_build_copy)"""
    out = []
    for it in ITEMS:
        out.append((it, os.path.join(repo, it["path"]), False))
        for a, b in BUILD_COPIES.items():
            if it["path"].startswith(a):
                p = os.path.join(repo, b + it["path"][len(a):])
                if os.path.isdir(os.path.join(repo, b)):        # the build tree exists: new folders too
                    out.append((it, p, True))
    return out


# ── rollback mode ────────────────────────────────────────────────────
if "--rollback" in args:
    later = []
    for it, p, build in targets():
        if build or not os.path.exists(p) or not os.path.exists(p + ".bak-" + FENCE):
            continue
        with open(p, "rb") as f:
            if sha(f.read()) != it["new"]:
                later.append(os.path.relpath(p, repo))
    if later:
        die("cannot roll back — changed again after this script (by a later fix or a local edit): "
            + ", ".join(later) + ". Roll the later fixes back first, newest first. Nothing was changed.")
    n = 0
    for it, p, _ in targets():
        bak = p + ".bak-" + FENCE
        if os.path.exists(bak):
            shutil.copy2(bak, p)
            os.remove(bak)
            n += 1
        elif it["orig"] is None and os.path.exists(p):
            with open(p, "rb") as f:
                if sha(f.read()) == it["new"]:
                    os.remove(p)
                    n += 1
    refresh_master()
    say(f"rolled back {n} file(s)")
    sys.exit(0)

# ── 1. state of every target ─────────────────────────────────────────
plan, done, skipped, later = [], 0, [], []
_applied = False                         # this script's marker is in the tree → it was applied
for it, p, build in targets():
    if not build and os.path.exists(p):
        with open(p, "rb") as f:
            if FENCE.encode() in f.read():
                _applied = True
for it, p, build in targets():
    cur = open(p, "rb").read() if os.path.exists(p) else None
    cs = sha(cur) if cur is not None else None
    rel = os.path.relpath(p, repo)
    if cs == it["new"]:
        done += 1
        continue
    if cs == it["orig"]:
        plan.append((it, p, cur, build))
        continue
    if build:
        skipped.append(rel)              # a stale build copy — the build re-syncs it
        continue
    if cur is None:
        die(f"{rel} is missing")
    if _applied:
        later.append(rel)                # applied, then changed by a later fix
        continue
    die(f"{rel} differs from GitHub main and from the patched version — local edits? "
        f"(commit/stash them or pull main, then re-run)")
if not plan:
    say(f"✓ already applied ({done} file(s) carry {FENCE}"
        + (f"; {len(later)} changed again by later fixes" if later else "") + ") — nothing to do")
    sys.exit(0)
if later:
    die("partly applied: " + ", ".join(later) + " changed after this script while other files are "
        "not patched — check the tree (git status) before going on. Nothing was changed.")

# ── 2. git status: an uncommitted change on a target is a stop sign ──
if "--allow-dirty" not in args:
    try:
        rels = [os.path.relpath(p, repo) for _, p, _, b in plan if not b]
        st = subprocess.run(["git", "status", "--porcelain", "--"] + rels, cwd=repo,
                            capture_output=True, text=True, timeout=30).stdout
        dirty = [l for l in st.splitlines() if l[:2].strip() and not l.startswith("??")]
        # a planned file was just proven byte-identical to its expected base (sha == orig): only other drift stops us.
        _ok = {os.path.relpath(p, repo) for it, p, _c, b in plan if not b and it["orig"] is not None}
        dirty = [l for l in dirty if l[3:].strip() not in _ok]
        if dirty:
            die("uncommitted changes on target files:\n  " + "\n  ".join(dirty) + "\n  (re-run with --allow-dirty to override)")
    except FileNotFoundError:
        say("  (git not found — skipping the status check)")

# ── 3. decode + compile every payload before writing anything ───────
tmp = tempfile.mkdtemp(prefix="bell_to_portal_")
blobs = {}
for it in ITEMS:
    if it["new"] is None:                # a deletion: nothing to decode
        continue
    b = zlib.decompress(base64.b64decode(it["blob"]))
    if sha(b) != it["new"]:
        die(f"payload for {it['path']} is corrupt")
    blobs[it["path"]] = b
    if it["path"].endswith(".py"):
        f = os.path.join(tmp, it["path"].replace("/", "_"))
        open(f, "wb").write(b)
        try:
            py_compile.compile(f, doraise=True)
        except py_compile.PyCompileError as e:
            die(f"payload {it['path']} does not compile: {e}")
say(f"payloads verified and compiled ({len(ITEMS)} files)")

# ── 4. write, all or nothing ─────────────────────────────────────────
written = []


def restore():
    for p, old in reversed(written):
        try:
            bak = p + ".bak-" + FENCE
            if old is None:
                os.remove(p)
            elif os.path.exists(bak):
                shutil.copy2(bak, p)                 # bytes + mode back (also for a deleted file)
            else:
                open(p, "wb").write(old)
            if os.path.exists(bak):
                os.remove(bak)
        except Exception as e:
            say(f"  !! could not restore {p}: {e}")


try:
    for it, p, cur, build in plan:
        _mode = os.stat(p).st_mode if cur is not None else None
        if cur is not None:
            shutil.copy2(p, p + ".bak-" + FENCE)            # keeps the mode for --rollback
        if it["new"] is None:                # a deletion: backed up above, then removed
            os.remove(p)
            written.append((p, cur))
            say(f"  deleted {os.path.relpath(p, repo)}{'  (build copy)' if build else ''}")
            continue
        t = p + ".tmp-" + FENCE
        os.makedirs(os.path.dirname(p), exist_ok=True)   # a new file may need a new folder
        open(t, "wb").write(blobs[it["path"]])
        if _mode is not None:
            os.chmod(t, _mode)
        os.replace(t, p)
        written.append((p, cur))
        say(f"  wrote {os.path.relpath(p, repo)}{'  (build copy)' if build else ''}")
except Exception as e:
    restore()
    die(f"write failed ({e!r}) — everything restored")
for s_ in skipped:
    say(f"  skipped stale build copy {s_} (the next build re-syncs it)")
refresh_master()

# ── 5. tests ─────────────────────────────────────────────────────────
backend = os.path.join(repo, "backend")
py = next((c for c in (os.path.join(backend, "venv", "bin", "python"), os.path.join(backend, ".venv", "bin", "python"),
                       os.path.join(repo, "venv", "bin", "python"), os.path.join(repo, ".venv", "bin", "python"))
           if os.path.exists(c)), sys.executable)
if "--skip-tests" in args:
    say("tests skipped (--skip-tests)")
else:
    say(f"running tests with {py}")
    env = dict(os.environ, PYTHONPATH=backend, SCALP_TEST_MODE="1")
    env["HOME"] = tempfile.mkdtemp(prefix="apply_home_")   # DEF-113: tests never get the real HOME (CL-22)
    failed, envmiss = [], []
    for where, t in TESTS:
        cwd = backend if where == "backend" else repo
        if not os.path.exists(os.path.join(cwd, t)):
            continue
        try:
            r = subprocess.run(["node" if t.endswith(".mjs") else py, t], cwd=cwd, env=env, capture_output=True, text=True, timeout=900)
            outp = (r.stdout or "") + (r.stderr or "")
        except FileNotFoundError:
            r, outp = None, "ModuleNotFoundError: node is not installed"
        except subprocess.TimeoutExpired:
            r, outp = None, "timeout"
        # the project venv can lag requirements.txt (PyJWT): retry such a suite with this Python
        if (r is not None and r.returncode != 0 and "ModuleNotFoundError" in outp
                and "No module named 'app" not in outp and os.path.abspath(sys.executable) != os.path.abspath(py)):
            try:
                r = subprocess.run([sys.executable, t], cwd=cwd, env=env, capture_output=True, text=True, timeout=900)
                outp = (r.stdout or "") + (r.stderr or "")
            except subprocess.TimeoutExpired:
                r, outp = None, "timeout"
        last = (outp.strip().splitlines() or [""])[-1]
        if r is not None and r.returncode == 0:
            say(f"  ✓ {t}  {last}")
        elif "ModuleNotFoundError" in outp and "No module named 'app" not in outp:
            envmiss.append(t)
            say(f"  ? {t}  could not run here: {last}")
        else:
            failed.append(t)
            say(f"  ✗ {t}\n" + "\n".join("      " + l for l in outp.strip().splitlines()[-25:]))
    if failed:
        restore()
        refresh_master()
        die("tests failed: " + ", ".join(failed) + " — every file restored")
    if envmiss:
        say("  note: some suites need the backend's Python packages; re-run them with that Python")

# ── 5b. JSX parse gate (esbuild from frontend/node_modules, if installed) ──
_esb = os.path.join(repo, "frontend", "node_modules", ".bin", "esbuild")
if os.path.exists(_esb) and "--skip-tests" not in args:
    bad = []
    for it in ITEMS:
        if it["new"] is not None and it["path"].startswith("frontend/src/") and it["path"].endswith((".jsx", ".js")):
            r = subprocess.run([_esb, os.path.join(repo, it["path"]), "--loader:.js=jsx", "--loader:.jsx=jsx",
                                "--log-level=error"], capture_output=True, text=True)
            if r.returncode != 0:
                bad.append(it["path"] + ": " + (r.stderr or "").strip()[:300])
    if bad:
        restore()
        refresh_master()
        die("JSX does not parse — every file restored:\n  " + "\n  ".join(bad))
    say("  ✓ esbuild parsed the changed frontend files")
else:
    say("  (esbuild not installed — the build will compile the frontend)")

shutil.rmtree(tmp, ignore_errors=True)
say(f"\n✓ {FENCE} applied ({len(written)} file(s)).")
say("  App change (backend): commit, then release so the machines get it.")
say("  Undo: python3 apply_bell_to_portal.py --rollback")
