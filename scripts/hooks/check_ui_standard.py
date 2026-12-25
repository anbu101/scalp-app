#!/usr/bin/env python3
# scripts/hooks/check_ui_standard.py — ── UI_STANDARD_20261225 ── (TD-366)
#
# pre-commit hook: new UI lines follow docs/UI_STANDARD.md, and every strategy of the registry has its place in the
# shared look. Looks only at lines the staged change ADDS (a line that was only moved does not count).
#   (hook)    check_ui_standard.py             staged lines + strategies
#   (manual)  check_ui_standard.py --all       counts the older lines that do not follow it yet (never fails on them)
#   --root PATH  another checkout
# An exception stands at the end of its line:  // ui-ok: <reason>
# Stdlib only. Exit 0 = fine, 1 = refused, each line named with what to use instead.
import collections
import os
import re
import subprocess
import sys

SRC = "frontend/src/"
KIT = SRC + "components/kit/format.js"
COLOUR_HOME = {SRC + "tokens.js", SRC + "theme.js", SRC + "strategies/displayNames.js"}
OK = re.compile(r"\bui-ok:\s*\S.{7,}")
# not counted as a fixed colour: the fallback inside a theme variable, a black shadow, the dark sheet behind a window
NO_COLOUR = re.compile(r"""var\(--[^()]*\)|alpha\(\s*["']\#000(?:000)?["']|boxShadow:\s*["'`][^"'`]*rgba\(\s*0\s*,\s*0\s*,\s*0\b[^"'`]*["'`]""")
OWN_PANEL = {"BB_V1", "BB_V2"}      # Bobbin and Baobab: their panel is a chart

# (name, files it does not look at, pattern, what to use instead); #123 or #1234 without a letter is a number, #000 a colour
JS = [
    ("fixed colour", COLOUR_HOME, re.compile(r"""[\s"'`(,:]\#(?:[0-9a-fA-F]{8}|[0-9a-fA-F]{6}|(?=\d*[a-fA-F]|(\d)\1\1)[0-9a-fA-F]{3,4})(?=["'`\s;,)])|\b(?:rgba?|hsla?)\(\s*\d"""),
     "colors / alpha(colour, percent) from tokens.js"),
    ("transparency glued to a colour", set(), re.compile(r"""\$\{(?:colors|C|T)\.[\w.]+\}[0-9a-fA-F]{2}(?=["'`\s;,)])|\b(?:colors|C|T)\.[\w.]+\s*\+\s*["'][0-9a-fA-F]{2}["']"""),
     "alpha(colour, percent): browsers drop the other form"),
    ("money by hand", {KIT}, re.compile(r"""(?:₹|\\u20[bB]9)\s*(?:\$?\{|["'`]\s*\+)|Intl\.NumberFormat"""),
     "fmtMoney / fmtPrice / <Money> from components/kit"),
    ("day or time by hand", {KIT}, re.compile(r"\.toLocale(?:Date|Time)String\(|Intl\.DateTimeFormat"),
     "fmtTime / fmtDay / fmtWhen from components/kit/format.js"),
    ("letters under 11 px", set(), re.compile(r"""\bfontSize:\s*["']?(?:\d|10)(?:\.\d+)?(?:px)?["']?\s*(?=[,}\s]|$)"""),
     "11 px or more"),
    ("browser question box", set(), re.compile(r"(?:^|[^.\w])(?:window\.)?(?:alert|confirm|prompt)\("),
     "useAsk or a Notice from components/kit/ui.jsx (the Mac app does not show the browser's box)"),
]
PY = [
    ("money by hand", set(), re.compile(r"""₹\s*\{|₹["']\s*\+"""), "money() / money_of() of pages.py"),
]


def rules_for(path):
    base = path.rsplit("/", 1)[-1]
    if path.startswith(SRC) and path.endswith((".js", ".jsx")) and ".test." not in base:
        return JS
    if path.startswith("monitor_server/") and path.endswith(".py") and path.count("/") == 1 and not base.startswith("test_"):
        return PY
    return []


def code_of(line, js):
    """The line without its comment; '' for a line that is only a comment."""
    s = line.strip()
    if js:
        if s.startswith(("//", "*", "/*", "{/*")) and not re.search(r"\*/\}?\s*\S", s):
            return ""
        return re.sub(r"(^|\s)//.*$", "", re.sub(r"/\*.*?\*/", "", line))
    return "" if s.startswith("#") else re.sub(r"\s#\s.*$", "", line)


def findings(path, lines):
    out = []
    for n, text in lines:
        if OK.search(text):
            continue
        code = code_of(text, path.startswith(SRC))
        for name, skip, rx, use in rules_for(path):
            if path not in skip and rx.search(NO_COLOUR.sub(" ", code) if name == "fixed colour" else code):
                out.append((path, n, name, use, text.strip()[:110]))
    return out


def git(root, *a):
    r = subprocess.run(["git", *a], cwd=root, capture_output=True, text=True, encoding="utf-8", errors="replace")
    if r.returncode:
        sys.exit(f"git {' '.join(a[:2])} failed: {r.stderr.strip()[:300]}")
    return r.stdout


def staged(root):
    """{path: [(line number, text)]} of the added lines; a line that only moved is left out."""
    diff = git(root, "-c", "core.quotepath=off", "diff", "--cached", "-U0", "--no-color", "--no-ext-diff",
               "--src-prefix=a/", "--dst-prefix=b/", "--", SRC, "monitor_server/")
    add, gone, path, n, body = collections.defaultdict(list), collections.Counter(), None, 0, False
    for ln in diff.split("\n"):
        if ln.startswith("diff --git "):
            path, body = None, False
        elif not body and ln.startswith("+++ "):
            path = ln[6:].rstrip("\t") if ln.startswith("+++ b/") else None
        elif ln.startswith("@@ "):
            n, body = int(re.match(r"@@ -\S+ \+(\d+)", ln).group(1)), True
        elif body and ln.startswith("+"):
            if path:
                add[path].append((n, ln[1:]))
            n += 1
        elif body and ln.startswith("-"):
            gone[ln[1:].strip()] += 1
    out = {}
    for p, lines in add.items():
        keep = []
        for n, t in lines:
            if gone[t.strip()] > 0:
                gone[t.strip()] -= 1
            else:
                keep.append((n, t))
        out[p] = keep
    return out


def block(text, head):
    """The text between the braces that follow head."""
    i = text.find(head)
    if i < 0:
        return None
    i = text.index("{", i)
    depth = 0
    for j in range(i, len(text)):
        depth += {"{": 1, "}": -1}.get(text[j], 0)
        if depth == 0:
            return re.sub(r"(?m)(^|\s)(//|#\s).*$", "", text[i:j])
    return None


def strategies(root):
    """What a strategy of the registry lacks. A table this script cannot find is said, never taken as fine."""
    reg_file = SRC + "strategies/registry.js"

    def read(rel):
        p = os.path.join(root, rel)
        if not os.path.exists(p):
            return ""
        with open(p, encoding="utf-8") as f:
            return f.read()
    if not read(reg_file):
        return []
    ids = re.findall(r'(?m)^\s*id:\s*"([A-Z0-9_]+)"', read(reg_file))
    tables = [
        ("its names", SRC + "strategies/displayNames.js", "STRATEGY_DISPLAY = {"),
        ("its colour", SRC + "strategies/displayNames.js", "STRATEGY_COLOR = {"),
        ("its names for Telegram", "backend/app/config/strategy_display.py", "STRATEGY_DISPLAY = {"),
        ("its code name for the Fleet Monitor", "monitor_server/strategies.py", "CODENAMES = {"),
        ("its adapter for the one strategy panel", SRC + "components/panel/models.js", "ADAPTER = {"),
    ]
    out = [] if ids else [f"{reg_file}: no strategy found, so nothing could be checked (did its layout change?)"]
    for what, rel, head in tables:
        body = block(read(rel), head)
        if body is None:
            out.append(f"{rel}: '{head}' not found, so {what} cannot be checked (moved? then change this hook too)")
            continue
        have = set(re.findall(r'["\']?\b([A-Z0-9_]+)\b["\']?\s*:', body))
        for sid in ids:
            if sid not in have and not (head.startswith("ADAPTER") and sid in OWN_PANEL):
                out.append(f"{sid} lacks {what}: {rel}, {head.split()[0]}")
    api = os.path.join(root, "backend/app/api")
    for f in sorted(os.listdir(api)) if os.path.isdir(api) else []:
        if f.endswith("_state_routes.py") and not f.startswith("test_") and not re.search(r"(?m)^\s*@for_licence\b", read("backend/app/api/" + f)):
            out.append(f"backend/app/api/{f}: no route under @for_licence, so a standard licence would get the strategy's rules")
    return out


def main(argv):
    root = os.path.abspath(argv[argv.index("--root") + 1]) if "--root" in argv else os.getcwd()
    if "--all" in argv:
        tally = collections.Counter()
        for p in git(root, "ls-files", "--", SRC, "monitor_server/").splitlines():
            if rules_for(p) and os.path.exists(os.path.join(root, p)):
                with open(os.path.join(root, p), encoding="utf-8") as f:
                    tally.update(x[2] for x in findings(p, enumerate(f.read().split("\n"), 1)))
        print("Older lines that do not follow docs/UI_STANDARD.md yet:")
        for k, v in tally.most_common():
            print(f"  {v:5d}  {k}")
        return 0
    bad = [x for p, lines in staged(root).items() for x in findings(p, lines)]
    lacks = strategies(root)
    if not bad and not lacks:
        return 0
    print("Not in line with the UI standard (docs/UI_STANDARD.md):")
    for p, n, name, use, text in bad:
        print(f"  {p}:{n}  {name}: use {use}\n      {text}")
    for x in lacks:
        print(f"  {x}")
    if bad:
        print("An exception needs its reason at the end of the line:  // ui-ok: <reason>")
    return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
