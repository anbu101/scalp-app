# license_server/update_pin.py
#
# ── UPDATE_PIN_20261208 ── (TD-173) the app updates to the Min App Ver release,
# not to whatever was published last.
# ============================================================================
# Min App Ver (admin UI) already decides WHO sees the update banner: an app
# below it. This decides WHAT the banner installs. The desktop updater
# (tauri.conf.json endpoint) and the VPS updater ask
#
#   GET /update/<target>/<arch>/<current_version>
#
# and get, when current_version is below Min App Ver, the update of the
# Min App Ver release itself: its latest-<target>-<arch>.json from
# scalp-releases (every release carries all four; CI copies forward the ones
# it did not build), turned into the flat {version, url, signature, ...}
# answer Tauri's dynamic update server format asks for. Otherwise 204 No
# Content: "no update". So publishing a release changes nothing for users
# until Min App Ver names it.
#
# The manifest's signature is the release key's (minisign); the app checks it
# against the key built into it, so this server cannot hand out a bad file.
# ============================================================================

from __future__ import annotations

import json
import re
import threading
import time
import urllib.request

MANIFEST_URL = ("https://github.com/anbu101/scalp-releases/releases/download/"
                "v{version}/latest-{target}-{arch}.json")
TARGETS = {"darwin", "windows", "linux"}
ARCHES = {"x86_64", "aarch64"}
CACHE_OK_S = 600
CACHE_ERR_S = 60

_cache: dict = {}
_lock = threading.Lock()


def vtuple(v: str | None):
    v = (v or "").strip().lstrip("v")
    if not re.fullmatch(r"\d+(\.\d+){1,3}", v):
        return None
    t = tuple(int(x) for x in v.split("."))
    return t + (0,) * (4 - len(t))


def _fetch(url: str) -> dict:
    req = urllib.request.Request(url, headers={"User-Agent": "scalp-license-update-pin"})
    with urllib.request.urlopen(req, timeout=8) as r:
        return json.loads(r.read().decode("utf-8"))


fetch = _fetch                     # test seam


def manifest(version: str, target: str, arch: str, now: float | None = None) -> dict:
    """The release's manifest (cached). Raises when it cannot be had."""
    now = time.time() if now is None else now
    key = (version, target, arch)
    with _lock:
        hit = _cache.get(key)
    if hit and now - hit[0] < (CACHE_OK_S if hit[1] is not None else CACHE_ERR_S):
        if hit[1] is None:
            raise RuntimeError(hit[2])
        return hit[1]
    try:
        m = fetch(MANIFEST_URL.format(version=version, target=target, arch=arch))
        with _lock:
            _cache[key] = (now, m, "")
        return m
    except Exception as e:
        with _lock:
            _cache[key] = (now, None, f"{type(e).__name__}: {str(e)[:120]}")
        raise


def answer(target: str, arch: str, current: str, min_version: str | None,
           now: float | None = None) -> tuple[int, dict | None]:
    """(http status, body). 204 = no update; 400 = bad request; 503 = the
    release manifest could not be read (the app retries later)."""
    if target not in TARGETS or arch not in ARCHES or vtuple(current) is None:
        return 400, {"error": "unknown target/arch or not a version"}
    mt, ct = vtuple(min_version), vtuple(current)
    if mt is None or ct >= mt:
        return 204, None
    pin = (min_version or "").strip().lstrip("v")
    try:
        m = manifest(pin, target, arch, now)
    except Exception as e:
        return 503, {"error": f"release v{pin} manifest unavailable ({str(e)[:120]})"}
    entry = (m.get("platforms") or {}).get(f"{target}-{arch}") or {}
    v = str(m.get("version") or "").lstrip("v")
    if not entry.get("url") or not entry.get("signature") or vtuple(v) is None:
        return 503, {"error": f"release v{pin} has no {target}-{arch} update"}
    if vtuple(v) <= ct:
        return 204, None           # that release carries an older build for this platform
    return 200, {"version": v, "notes": m.get("notes") or "", "pub_date": m.get("pub_date") or "",
                 "url": entry["url"], "signature": entry["signature"]}
