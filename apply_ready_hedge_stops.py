#!/usr/bin/env python3
# =====================================================================
#  apply_ready_hedge_stops.py  —  fence READY_HEDGE_STOPS_20261130   (on main c2c0cca6)   DEF-122, TD-140
#  Dhivakar 30 Nov ~07:55: the Dashboard's "Carried stops at broker" said
#  "2 of 4 armed" in red after the Kite login, yet both stops of his carried
#  Iron Condor were ACTIVE at Kite. The other 2 legs are the BUY hedge wings
#  (L3 / L4: no SL, no TP), which never get a stop. The row counted them as
#  missing stops.
#  Now /api/fleet/ready also sends no_stop (carried BUY legs with no SL / TP
#  and no GTT) and the row counts only the legs that should have a stop:
#  "2 of 2 armed · 2 hedges need none", green. A SELL with no GTT, or any leg
#  with an SL / TP but no GTT, still counts as missing (red).
#
#   backend/app/api/fleet_ready.py                 carried_stops(): no_stop
#   backend/app/api/test_fleet_ready.py            TC-READY-0016, 0017 (0005 / 0011 carry no_stop)
#   frontend/src/components/calm/readyStops.js     stopsSummary() (new, pure)
#   frontend/src/components/calm/ReadyPanel.jsx    the stops row uses it
#   frontend/scripts/test_ready_stops.mjs          TC-RDY-0024…0030 (node)
#   frontend/uitest/test_ui_ready.py               TC-RDY-0031 (browser; only with the app closed)
#
#  Run ONLY this script:  cd ~/dev/scalp-app && python3 apply_ready_hedge_stops.py
#  Options: --repo PATH  --skip-tests  --allow-dirty  --rollback
# =====================================================================
import base64, hashlib, json, os, py_compile, shutil, subprocess, sys, tempfile, zlib

FENCE = "READY_HEDGE_STOPS_20261130"
ITEMS = json.loads(r'''[{"path": "backend/app/api/fleet_ready.py", "orig": "cde1ef745fb4f1bf9011eedb083f4e18c5e5b73ada053e398a4b558ceec9400b", "new": "f1b34ad07e72c0d979266112f404cce5515ee39e0d1a0ca7dd862de8b0c3a6a6", "exec": false, "blob": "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"}, {"path": "backend/app/api/test_fleet_ready.py", "orig": "c1c6e8b06b0177a5c5e2688ca9a80de70322bb3733a97a548f84a68ba8963568", "new": "65e20dae88b5018a3fb2005af42ab035bca80fb3bbeae335480beb0a8b7818fa", "exec": false, "blob": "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"}, {"path": "frontend/src/components/calm/readyStops.js", "orig": null, "new": "ec9bfb7fad3138159a3caed2b6336f88d1a27bea8eacc71b1678526c8fd31042", "exec": false, "blob": "eNp9VFGOGkcQ/d9TvIwsZ0bBDOCVpWDhyPESJ/ImXhny4axWbDNTwIShG3U32V1jJB/Cd8l/juKTpKqbYbEsLUKiu6vqvVevq8lzzKzRnnSZO1vkhVmtjSbtXV6oepVbUuXdyJu1a//t8OXTZ3z5/Im/eDd8efZ+8uvw7PVwMhq/vRhNep3es273aafJSM+Gvzzp9nrZSZ5jvCAkr5S1FZVwggflMbVmSTaBNTcwM3hOeieEWCtNdR+XzitPLXi69VcidIVcrat8VhP5qO17J/BFRJ4E5DZeNgf4+c/3WFA5J9xUeo70t1c4f5qfn/ahDUbnLfkZX4Sf1+NxBk1UOtkJUgvOoPJCUMmhR2E27FUJNVeVdj4oDpx99Jq27IoTfuC9MDqpTHrSXW8f+u9fXgZNLtAJvGbPE6RzS6SzVqCKRaexiGOWykw6Gw3PWbaxUPoONc2Zxi94w92Afb7AdOP37bB+X9V1MEiEszj+Bp2snP1nbavKOdbZxh/cKt+99dzL/UgUtlrzLHhyfhL83lu84mmwG83tMYpmvpLawgN4tSR9Zm40gjtFbYqlEK0V+9X5sd89RXqwjbujWIFSSmbclwQl7xnotvJZRP3wdon9R+J/kTXlglshVm+04NfVPxSR31SepH0+YsqCrZkSRHx2QrfSIWYbXXipCyJGm9VK2bs0bFrYHrUwwEzVjidQ+Pcb7Hi13WXYnoB9lTEIRANEBHz8iMurrD2rak82TYsMgxco8PgxijZfmMuec2E1Q/qd1PGRnvtFxgr9xrKVm7puEg5CDtHLpCprSlpIjlxTjbHf2pdcPb9XydysMpDyNG0KSlPdQtSneWTTqE8a6PAUdrL7Wm3kT+DB6t+VX7RXlWYUbcKYBKAWHkDl8RdMCT/Zc9xH929k0JD/hGt5PI+2cb+LCc0Wg8EAXU5KEvSRuGQX4L8NuxCXMD+667Bu/I56OLFzZLhZst3XkhwABTIq211fNYXBFWdWdLjudnzsjCUXmh3h3SirkzhRrCYMa5gfefQypWpaE+7IB5m1mcv78uYw8rwsFlQsj292z/Xw1cakr26h0RRDLwbxQlgV9yzsU1VK74+2IWEnf0jsJ8kynHzlxO7kfw3VBEc="}, {"path": "frontend/src/components/calm/ReadyPanel.jsx", "orig": "c1611ce66c4464e03c8ade5820b0ba53b3b86a4764ae47fcda790d0e7410e90d", "new": "18c7a0d96c857f063c8faf3d8ab5f58d39186bf77b36176f34f7cfaa1072587c", "exec": false, "blob": "eNqlWWtuG0cS/u9TlAdGMJOQQ0p2vBtatCFLTOKNLAmivMFGEKgmp0l2OJwh5iGJYgbwIXKGvcL+36P4JPtVd8+DeiSLXcAWOT3dVdVfVVd91ex0aJrEUSajoJMmk84kXq7iSEZZ2pmIcNk5kyJYn4pIhv6v6S19+fw7ffn9M/7R2WD/8B+j0/3jwdFot7v7emdn56/lO/f8sN192fWedTrkaBE0jRPK5pLilYycHo0lBiR1v+vtfEtxRIJupFwEYt3Ck6RQ4c9K8hIVzfBXZLTM0wzrSEUsdhWKiaSbuYy02KVIFjLT0lNt5S8yiYO5oDCeqYjcTC0lRCdQdBTPIIPGeZbFkdei/WgmQzOPBbtxFK6NYPNGpZRCdL7CXKtmKmXQIhnN2Ez3G5rHN3gVrSnNEpHJmZIpCWxPJEsZeC0WK6JAG5pm8SqlhVxlhD3xyDiJF9gpA3T04e8DmogkUTKgUM7SpjWYq0Xif7T2fBbK0KbUuTN77aSZyPK0RR2xUh0xmezaEa1cD05DKbNOoj0ir2WyJsCfQr4KYRq2EfnPFCIgyWhDeSoPRBiOxWTR4ofBdConmf46hFxJBcfOkhzIm2TOm3rlTGb7K/VepPUc3+/gH9swxnBz8sf9s58G56Ph+f7Z+ejjh+N7SwzkQ5mmKo6a6zTWx2J5X0ftg06gUsTJmiel20vhhGG+hOx1vdrgMuR3zhsiAsBbsf7j4PCHAew8OR3aiH/ZJfdw8H17Z3fXs3NrJQctOm/R8LRFZ/uHHz4NG4r4aMGeZ5M4QkwfnpxTHwviRY8O/HzVohuRRPydP1s0FgE/BPBOi1QQSn5a5hlipIAQka6jCU3zaJIBIcb+b2kcuSuRzTE9UplHm2dERlcCTeJGKI7hbDJ3r15same5XvFiw+uKK7vyDRaqKbnPEz9eeAjBBJEeyRsaJEmcuFc/np+f0otN4ptAK670ikRmeRJRgpQBQzBUPHsmbzUslZkqPU3kCY6rG8U3HxV2hsMP41j4Ifznej4MOxRr1zP2W6E8622fduirr/T3vT59y9+NFNp7EE5au9n8fL5cQoV77VH/rRaq94ZHKzzKw/BNhVXQNCdbr2Q8pWvq9/vkRPlyLBOH3mHga9rpdrvUo+sKLpUei2M34B2cI/FgCw9UlNvxs/goRjxInjjMEqQ715FR+4f3TgsxMY/zpEfObjtQM5VhaKkieH5riOfs7PZoKsIUSY5T3S9IopiznyrR+SkOFyITDhXsiTcPXYHzrHO0KyMxDpGwGvFygXSC7De8BBbluXc3yJYikIFVqQVXASb5nZldZg/XhKhbwV5Jv2uRaFFyWUXlKU6ISqWPlUOZZbDGvSgj2rmX6Bwk5PrdvZz38GUj9znepTaZ9N5cYxJVu8qSXLbsGOe2OcPSq6310xhOdW/1fm5t7JvAmObhVIUwG/qtBGt0j+6emIkouvOvRZhLBBHHR7lScP3pkXh6nXh0nd5jj5Kn1yWPrDNeLFp0YcCpMr7bdJw+MVWg2CjOo0BOUQsDA6qJAddCbFydwcUA+wOoRgLdrpnTQv3B4fHKdVqaUTcJpUiq6VllnNXdsloumxlnQ77vp+Urzo44+1WcH3GJf6/LPoewGKO4AxjDB3COxnmq6cdBqLjiZQrhB1Sa2cfVdu4Z7kCcE/qOeXDKhf2N/VIQyo+2tb9h0YWR2N/oD7zFoWxnMs1U0He0y9qahDjWi2m25tkbMIMow2FWEQiAPvDY5Lk/jgNYy+9+lmo2x4zX3W6LJnmSxkgZrBGOduAYkYeZA1c7q1gxniaL/GhXvdwtw4ZoJYIACahHKAvDU/82LVa3pL8uA/qGdvGIyjCOk0AmZyJQedqzxc1XUQQS06ZX5fsedWvBnAVmSYw44dqFYwqGCVvjkE11rkXittuT9njWXiWKi7IHG+OVmKhsXW2l67/GJnaoKN5C4qbz9XZ1Pjr54cPx6Gj/fZOP6urcfV1VZ1TWlEpVYib5rIsoXYFVRRnz0P1kghxAHULWFEvkvlhzNBMs1yJS6Rxl9+tOsSkB5hoGzL58/idjrCcWex0TFG8BgLcdhGfxDYJPIX75cCJd6xXAAhQsgBWPB1ygrk286Djpb1Rg40cL6W/0R3E/cCz9AcLIfbeAVIRqFn3I5BJ+c9gHOhh+BbFW0/WBbgM40oDHRLbHMgMn54MxE6se6SDYjpzX7AurdA+LosdUq4jJfPsPLWgq0MGNsx9U8XGA4FpozT+rIJsjsBp6S80iUaI9V0Ego77DCdypjbkxy75DqbSmf3c/ir9tbcUoKNmFxvQSRwyWD+cozAujmTq17o3xd4lBh015ApHGoa32leZj5Bl5m+0zLEAkYfPKEw6SwRvdlKFRNOXvgdxe1/Fla7o97XVtr/s3RF3JtHRbAoaX7gcA9ZNCFrTcgds/cPl6gClW0SQE3CTg9aP0rUEDUsMADK/gNY13FybRohq8x5ctZsHVqDkzivmIYOYxvjw+UxckbdVvv9Hz1DdF/B7fqiTecRnybUmuFd2dLPDi+XP3jrnknY/RCJUPRx2Pz1G4TfsxAswqgfR6pdACdaVuDPLjSWRECpYhWORUzfLEyBS+rWP0vG/Bbgjl/lLL1cf9na+fsb2NSRoIlDxaAHhUnaKBuW4twW+rdbaVHJk3EIDS7oMF4NS57sSUWZ/7TK8Jka6TzMgesDbrMtexADrem9I5tUMIOXVNJacqWWFaUbyHdE6XvXaehI4VUC7DEJZh8TtfzxlhoJyh/Y7nh12JE8W27f90dlSL5AU3KkIb5Y9G5/ufzj6MRu985PMwfOfzxYFnDbw/yczRU1xWWAqUzH3t5PJli5zROBTRotRboJ9Ho0Wu9Nh9FqyrX0pS+GIjfXSnKYoRd09UlEBzPxDnJfkqkdcot+hVSZoa7hf/hd90YP6fXquI9jROUCYMZ+FeZSmzeYzk6ZyeDM8dyycrV2kvVufKq6HYNywXXaT2s0izkWQ/crw6xo9ToZi42vbySVArSY9BarbBR6NJTrdwtYBuHcMzne74m2bT0pDpah9Mpi+ceAEAGoOXWnZ9f/D9YHA4Oj0bnJwOjh+Qk5cVORnH2Zx+UlDC+swV0jjHcSUxzaS5PzOAgF6QVUf6hkhk5i6tVOxi7ppMow8oVToy9ygjHeia19gruPJSjq9xZiqFHq4NSLzU2KRK9TykPz3QMi2GyUZaZe8piECNmhiZdf/+Vyk8rSy3oD0UBFOQwERi0XY5V7NAvhxhkWxq+f4S6y8cviPhN3o0bYC3dSnoXHpWY73iy+ffnUsdAf/T5Q/4RTDTOWGW4i+8iVTEyVe70mCaR1xWQEPR56Z8uamT83YSN0HXvKVy9QOfskwsZHSI3N8r7zze9h/eobVpp6WrWlEVyVKyV+nwV3k6N+P+UqzKklBdrLkTXzV5guf5v6KFcBkpz5SMbZqaSsM6NBnT1Kj/2PXvY63PijnKw9YH3KtXsRKw7R00ACLPYt3P8MOr3e6KieVS3Fp2WM+u2lJMfv2qu0UhmQDeDtWdbnccQwbbGHKealrSPJmCFj/R/qDSAqmqf6ptAKsNZ1R1VGHVUd2G6Khe6Y6q0viAsPPHIRiHhpUZcxzmyyYlT5dNDj7fraFD1CDIobgL1lq3c1eWXOom1PSPQAGUYucvLOmht/Y6891KAQcm+6ys/2T7D3Mm+YxjqzWHKglPv+Q4PEmfNXafPsAF2TjZPpsNim1ku3x5595ZHiAyrywPM8jHAq9aQH9ugk4Z+k6f3AObp3D6PGdLyF7jwkA3oaaPN1mpRKCo+35DnMo2XzeGGkWd0U3e5p7TQQNRdwxAtNzrpqSNsN2t25sSc1O7S8RFg6NWyN+DtPHLRgNQVrS12EArTOnVs/8I3D9FxtjZwEVs42J/f8li+/vKScSp8aYJyz1gvOJ+/HGNqKCwZfqie1nt/GP9O43ztpqwc1lsya3EmV9yKoGaP5tbvwa2YxHU0A7MikaYbi+6iqMXG91ngeDrJoQHufDZ4cJ0YVcsGcTGKJggtQe6TlSynMdDpSoTj8eKfl3vx05uInRgf2UyrQGKsPkZaitOTAdrb60qIbuX6EmrJ41ps+19yncb7uXYXH2ZkcQcCvaq9l6TDB4pGk0yx7Tug1lAYfrewvbAtuBUffB/AE7HJKA="}, {"path": "frontend/scripts/test_ready_stops.mjs", "orig": null, "new": "4e66403399516c5478ffa25d08366ba4f5387b73444afe3ca6459365860a13d4", "exec": false, "blob": "eNqdVu9u2zYQ/56nOBAFLCGqLLnpPwfZUCROmzVoijgb0GWGS1u0zVoSDZKu6xkG+mkPMPQZ9gr7vkfJk+yOsmKpcbB2gCGL5N3xdz/+7qhmE0Za5VbkSdMMtZxZ07TC2L4WPFn2jVUzE2YfDNx8/gI3Xz7jDy47L07e9V91Tl52+t2ri7fdfitqPYnjR1Fp4Z10Th/GrZYPV8cPL0/ePYyi1sHN57+i6FG012zC1UQAO+ZaS5GA2wO4hYFWU6EZaLVow9kxTEQyFrCQ+diAnaDBED2WkCvnAoMlJMLIcQ5cC5zFdTXHTBLagRvIpDHou4nvnUzkRz7lGhDmG/URoqftx5/awFqgRnCAMTKRMJA5aJEEMFB2svFM5UdB8F5LK/yQggPulohvI25PZjOlLayAFk5lKrrLfBjAQmO47TCbJlZkMxrAmiJnwGiT9siww20Mm80SqesWqmbxQck8ADTKeSbqhjNuJ1XTEe7+8+X5lXqLCwHQ8pU6LSbrnnOdouPeUOXGwqvOZQeOyi28WhSvCB5mwvIQvXz/cOOFyNGpkqZHSL0iIc8PgDniHG99Rn41hm6t0TAjXhm6VBktDAgbWoQhw6fRQ/obKsSUi9waN+Jpxsrduu6UimBsbkfP2Bbwqjj+7jzLuF62oYuUHAFfcGmhyNKrMbYDoR9OtBhhxL1UWBhxmRoMEQWgpvRf7jSciCFNeMRnAGNlUR48tz4c/QCrPYDCbIwmP3Uv3oTGatS1HC09NEXki7sLzv0QXeUIPHQ8OoKFjymp6f7+oYunUhGmauwxgLcvul0ABvtAAPxDWKOjSI0gjRDoHT6nL87Otz74h3PXCMdNjWlc5ODGCxr3mIu8LrPGAseUlUvyegUywVo8O+7/0kLPVIxNGw4whLQTV0ttaAVYddt3V6/uLQxDBese6ZOI9Fil50BZ9Q1TdA/0KBsOBUBgrVqfufnjTxhrIXJouMbQ2tj983dpaCAXOJGjpBosQKa63tkxCXgFv19M22D1HOsOx9dMTUlp/x2H9Uh1X4N/DLhEvha7ZYl6THObZuTAYreCRlzZogJqVbIUO0B3AQ54Qgjj/4nwCfBal0XAONPtnJ/jUKZp0ZCx924ODiKCUtlLGsLvbxDvVkGrpoK4ooIoqOTX+8b8dmfyFAZipPAaIa4dt6hzvAuIYZ4NhIYGTtDtYBX8KrRKJpxeXaDGIfCRRRtpA3cPUW/hg7Q4oEYRTqLka2tLYYujuq6fVT5H4tY+4t85/3WaPRfimi24zinX+2GyHlFS2t2PivV2UvQMTzdd1opluLnBK0VDYnGyQSEGTsBkSgdNKpmnXJc5f8tpRztrPsLTdvR8r2DimmBuqSvKtIL8vhrY1rRTVLytmHjDCxmbjfVOFp8Dz0GlCaplwIdT/Hqg6igh4pUs0sR3x2HoG6ZQZbvejG71Fj1vxwfQsBzjQKIWeeN7yK000ZLQspG5iCcY8I7M7ra0ghaZpIJWtlioSxUAMQVXVzR6AuKTvEdi+GGGWpyQXjbKQgVpIkzihcHzoSg+A4XWitqeR1m5uvALbZIOkUz8frzlocjL2XytmPiWF1oOqnUWFHuU2ZNU4LpY2D4phb3qtfj+t/zBqrjlfwRGNyQD3OviNVu34cFKTddNeuKd44zWRVma9xhnptVQGBMSOV4ZIkbvCBf/BcdhrRU="}, {"path": "frontend/uitest/test_ui_ready.py", "orig": "9c9259e156fe7808b459bb171d40d2c5fae6ec7d7ee24c40c1cb4ad21884d4ca", "new": "a85d74508b65bccbd95b041af4e37834df338cb96723bc9afe53165bba85f2d4", "exec": false, "blob": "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"}]''')
BUILD_COPIES = {"backend/": "desktop/src-tauri/backend/", "frontend/": "desktop/src-tauri/frontend/"}
TESTS = [["backend", "app/api/test_fleet_ready.py"], ["root", "frontend/scripts/test_ready_stops.mjs"]]   # [where, path]: 'backend' = run from backend/, 'root' = from the repo root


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
PARENTS = {"backend/app/api/fleet_ready.py": ["READY_PANEL_20261118"],
           "frontend/src/components/calm/ReadyPanel.jsx": ["READY_PANEL_20261118"],
           "frontend/uitest/test_ui_ready.py": ["READY_PANEL_20261118"]}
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
tmp = tempfile.mkdtemp(prefix="ready_hedge_stops_")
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
say("  App change (backend + Dashboard): commit, then release so the machines get it.")
say("  Browser check TC-RDY-0031 is in frontend/uitest/test_ui_ready.py: run it only while the app is closed.")
say("  Undo: python3 apply_ready_hedge_stops.py --rollback")
