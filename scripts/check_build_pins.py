#!/usr/bin/env python3
"""
── BUILD_PINS_20270101 ── (TD-440, DEF-430, DEF-431) The packages of the app are those of backend/requirements.txt, not the newest of the day.

  python3 scripts/check_build_pins.py            after pip install, with the Python of the build: every package the app needs, also the
                                                 indirect ones, is in the list and installed in that version. Every build runs it.
  python3 scripts/check_build_pins.py --wheels   before raising a version: has it a ready wheel for Python 3.10 on all four platforms?
                                                 (asks pypi.org, about a minute)
"""
import json
import os
import re
import ssl
import sys
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from importlib import metadata

try:
    from packaging.requirements import Requirement
except ImportError:                                    # a Python without our packages: pip brings its own copy
    from pip._vendor.packaging.requirements import Requirement

LIST = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "backend", "requirements.txt")
WITH_PYTHON = {"pip", "setuptools", "wheel"}           # these come with Python itself
# platform: (its sys_platform, wheel tags that run there). Linux: glibc 2.35, Ubuntu 22.04 and newer.
PLATFORMS = {
    "Mac ARM": ("darwin", r"macosx_(\d+)_\d+_(arm64|universal2)"),
    "Mac Intel": ("darwin", r"macosx_(\d+)_\d+_(x86_64|universal2|intel)"),
    "Windows": ("win32", r"win_amd64"),
    "Linux": ("linux", r"manylinux(1|2010|2014|_2_([0-9]|[12][0-9]|3[0-5]))_x86_64"),
}


def key(name):
    return re.sub(r"[-_.]+", "-", name).lower()


def read_list(text):
    lines = (x.split(" #")[0].strip() for x in text.splitlines())
    return [Requirement(x) for x in lines if x and not x.startswith(("#", "-"))]


def version(req):
    """the one version a line allows, or None"""
    spec = list(req.specifier)
    return spec[0].version if len(spec) == 1 and spec[0].operator == "==" and "*" not in spec[0].version else None


def installed_faults(reqs, dist=metadata.distribution):
    """what is installed here and does not follow the list; reads only what the app needs, not what else this Python holds"""
    here = [r for r in reqs if r.marker is None or r.marker.evaluate()]
    want = {key(r.name): version(r) for r in here}
    faults, seen, todo = [], set(), [(r, "backend/requirements.txt") for r in here]
    while todo:
        r, by = todo.pop()
        k = key(r.name)
        if (k, frozenset(r.extras)) in seen:
            continue
        seen.add((k, frozenset(r.extras)))
        try:
            d = dist(r.name)
        except metadata.PackageNotFoundError:
            faults.append(f"{k} is not installed (needed by {by})")
            continue
        if k not in WITH_PYTHON:
            if want.get(k) is None:
                faults.append(f"{k} {d.version} has no fixed version (needed by {by})")
            elif want[k] != d.version:
                faults.append(f"{k} is {d.version}, the list says {want[k]}")
        for q in map(Requirement, d.requires or []):
            if q.marker is None or any(q.marker.evaluate({"extra": e}) for e in {"", *r.extras}):
                todo.append((q, k))
    return sorted(set(faults)), len({k for k, _ in seen})


def wheel_gaps(req, files):
    """the platforms without a ready wheel of this version (pip would build it there from source, with the newest tools of the day)"""
    wheels = [f[:-4].split("-")[-3:] for f in files if f.endswith(".whl")]
    runs = [w[2] for w in wheels if any(t in ("py3", "py310", "cp310") or (w[1] == "abi3" and re.fullmatch(r"cp3\d+", t) and int(t[3:]) <= 10)
                                        for t in w[0].split("."))]
    return [p for p, (plat, tags) in PLATFORMS.items()
            if (req.marker is None or req.marker.evaluate({"sys_platform": plat}))
            and not any(t == "any" or re.search(tags, t) for t in runs)]


def ask_pypi(req):
    from pip._vendor import certifi                    # python.org's Python on the Mac has no certificates of its own
    ctx = ssl.create_default_context(cafile=certifi.where())
    for _ in range(3):
        try:
            with urllib.request.urlopen(f"https://pypi.org/pypi/{req.name}/{version(req)}/json", timeout=12, context=ctx) as r:
                return [f["filename"] for f in json.load(r)["urls"]]
        except Exception as e:
            err = e
    return err


def main(argv):
    with open(LIST, encoding="utf-8") as f:
        reqs = read_list(f.read())
    if argv == ["--wheels"]:
        reqs = [r for r in reqs if version(r)]
        with ThreadPoolExecutor(16) as ex:
            answers = list(ex.map(ask_pypi, reqs))
        faults = [f"{r.name}=={version(r)}: " + (f"no answer from pypi.org ({a})" if isinstance(a, Exception) else "no ready wheel for " + ", ".join(wheel_gaps(r, a)))
                  for r, a in zip(reqs, answers) if isinstance(a, Exception) or wheel_gaps(r, a)]
        n, good = len(reqs), "have a ready wheel on all platforms that use them"
    elif not argv:
        faults, n = installed_faults(reqs)
        good = "are installed in the version of backend/requirements.txt"
    else:
        print(__doc__)
        return 2
    for x in faults:
        print("  x " + x)
    print(f"build pins: {len(faults)} fault(s) in {n} packages" if faults else f"build pins: {n} packages {good}")
    return 1 if faults else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
