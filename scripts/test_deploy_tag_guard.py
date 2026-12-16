#!/usr/bin/env python3
# scripts/test_deploy_tag_guard.py — ── DEPLOY_TAG_GUARD_20261216 ── (DEF-185, TD-254) TC-DEPLOY-0001…0019
#
# deploy-scalp.command never deletes a tag that is in use. Every case runs the REAL script
# with /bin/bash (macOS's bash 3.2) against a throw-away clone whose origin is a bare repo
# in a temp folder: a fake `gh` (run list from a JSON file, release deletes only logged),
# fake `open` / `clear`, a throw-away HOME and no global / system git config, so there is
# no credential helper and nothing can reach GitHub. Nothing here touches the real origin.
#   python3 scripts/test_deploy_tag_guard.py      (stdlib + git; jq if present; exit 1 on a failure)
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCRIPT = os.path.join(ROOT, "deploy-scalp.command")
BASH = "/bin/bash" if os.path.exists("/bin/bash") else shutil.which("bash")
CONF = "desktop/src-tauri/tauri.conf.json"
STAMP = "backend/app/version_stamp.txt"
F = 0
WORLDS = []

FAKE_GH = r"""#!/bin/bash
# fake gh: run list answers from runs.json (filtered by --branch, through --jq as gh would);
# release delete / anything else is only logged.
W="$(cd "$(dirname "$0")/.." && pwd)"
echo "$*" >> "$W/gh.log"
case "$1 $2" in
  "auth status") [ -e "$W/gh_noauth" ] && exit 1; exit 0 ;;
  "run list")
    [ -e "$W/gh_fail" ] && { echo "HTTP 401: Bad credentials" >&2; exit 1; }
    branch=""; expr="."
    while [ $# -gt 0 ]; do
      case "$1" in --branch) branch="$2"; shift ;; --jq) expr="$2"; shift ;; esac
      shift
    done
    [ -e "$W/runs.json" ] || echo "[]" > "$W/runs.json"
    if command -v jq >/dev/null 2>&1; then
      jq -r --arg b "$branch" "[.[] | select(.headBranch == \$b)] | $expr" "$W/runs.json"
    else
      python3 -c 'import json,sys
for r in json.load(open(sys.argv[1])):
    if r["headBranch"] == sys.argv[2]:
        print("\t".join([r["status"], r["conclusion"] or "-", r["headSha"], r["createdAt"], r["url"]]))' "$W/runs.json" "$branch"
    fi ;;
  *) exit 0 ;;
esac
"""

FAKE_MKTEMP = r"""#!/bin/bash
# fake mktemp: runs $W/mktemp_hook.sh once (another session acting at that moment), then the real one
W="$(cd "$(dirname "$0")/.." && pwd)"
if [ -e "$W/mktemp_hook.sh" ] && [ ! -e "$W/mktemp_hook.done" ]; then
  touch "$W/mktemp_hook.done"; /bin/bash "$W/mktemp_hook.sh" >/dev/null 2>&1
fi
PATH="${PATH#$W/bin:}" exec mktemp "$@"
"""


def chk(tc, msg, ok, info=""):
    global F
    print(("  ok   " if ok else "  FAIL ") + f"{tc} {msg}" + ("" if ok else f"\n        -> {str(info)[-1500:]}"))
    F += 0 if ok else 1


class World:
    """A temp folder: remote.git (bare origin), work/ (the checkout the script releases from), bin/ fakes."""

    def __init__(self, version="1.2.3"):
        self.d = tempfile.mkdtemp(prefix="deploy_guard_")
        WORLDS.append(self.d)
        self.remote = os.path.join(self.d, "remote.git")
        self.work = os.path.join(self.d, "work")
        self.home = os.path.join(self.d, "home")
        self.bin = os.path.join(self.d, "bin")
        for p in (self.home, self.bin):
            os.makedirs(p)
        for name, body in (("gh", FAKE_GH), ("mktemp", FAKE_MKTEMP), ("open", "#!/bin/bash\nexit 0\n"),
                           ("clear", "#!/bin/bash\nexit 0\n")):
            p = os.path.join(self.bin, name)
            with open(p, "w") as f:
                f.write(body)
            os.chmod(p, 0o755)
        self.env = dict(
            os.environ, HOME=self.home, PATH=self.bin + ":" + os.environ.get("PATH", "/usr/bin:/bin"),
            SCALP_DEPLOY_REPO_DIR=self.work, GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1",
            GIT_TERMINAL_PROMPT="0", GIT_AUTHOR_NAME="This Session", GIT_AUTHOR_EMAIL="this@test",
            GIT_COMMITTER_NAME="This Session", GIT_COMMITTER_EMAIL="this@test", TERM="dumb",
            GH_CONFIG_DIR=os.path.join(self.home, "gh"), GH_TOKEN="", GITHUB_TOKEN="", GIT_PAGER="cat")
        for k in ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE"):
            self.env.pop(k, None)
        self.git(self.d, "init", "-q", "--bare", "-b", "main", self.remote)
        self.git(self.d, "init", "-q", "-b", "main", self.work)
        self.put(CONF, '{\n  "productName": "Scalp",\n  "version": "%s",\n  "identifier": "t"\n}\n' % version)
        self.put(STAMP, version + "\n")
        self.put("desktop/src-tauri/" + STAMP, version + "\n")
        self.put("README.md", "x\n")
        self.git(self.work, "add", "-A")
        self.git(self.work, "commit", "-qm", "base")
        self.git(self.work, "remote", "add", "origin", self.remote)
        self.git(self.work, "push", "-q", "-u", "origin", "main")
        self.runs([])

    # ── helpers ──
    def git(self, cwd, *a, env=None):
        r = subprocess.run(["git", *a], cwd=cwd, env=env or self.env, capture_output=True, text=True)
        if r.returncode:
            raise RuntimeError(f"git {' '.join(a)}: {r.stderr}")
        return r.stdout.strip()

    def put(self, rel, text, base=None):
        p = os.path.join(base or self.work, rel)
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "w") as f:
            f.write(text)

    def read(self, rel):
        with open(os.path.join(self.work, rel)) as f:
            return f.read()

    def runs(self, rows):
        with open(os.path.join(self.d, "runs.json"), "w") as f:
            json.dump(rows, f)

    def run_row(self, tag, sha, status="completed", conclusion="failure"):
        return {"status": status, "conclusion": conclusion, "headSha": sha, "headBranch": tag,
                "createdAt": "2026-12-16T04:25:47Z", "url": f"https://github.com/o/r/actions/runs/{len(sha)}"}

    def flag(self, name, on=True):
        p = os.path.join(self.d, name)
        if on:
            open(p, "w").close()
        elif os.path.exists(p):
            os.remove(p)

    def gh_log(self):
        p = os.path.join(self.d, "gh.log")
        return open(p).read() if os.path.exists(p) else ""

    def remote_tags(self):
        return self.git(self.d, "ls-remote", "--tags", self.remote)

    def remote_main(self):
        return self.git(self.d, "rev-parse", "main", env=dict(self.env, GIT_DIR=self.remote))

    def head(self):
        return self.git(self.work, "rev-parse", "HEAD")

    def release(self, version, where=None, annotated=True, who=("Other Session", "other@test")):
        """Another session's release: bump commit + push main + tag + push tag (in `where`, default work/)."""
        cwd = where or self.work
        env = dict(self.env, GIT_AUTHOR_NAME=who[0], GIT_AUTHOR_EMAIL=who[1],
                   GIT_COMMITTER_NAME=who[0], GIT_COMMITTER_EMAIL=who[1])
        self.put(CONF, '{\n  "productName": "Scalp",\n  "version": "%s",\n  "identifier": "t"\n}\n' % version, cwd)
        self.put(STAMP, version + "\n", cwd)
        self.put("desktop/src-tauri/" + STAMP, version + "\n", cwd)
        self.git(cwd, "add", "-A", env=env)
        self.git(cwd, "commit", "-qm", f"v{version} [arm] [win]", env=env)
        self.git(cwd, "push", "-q", "origin", "main", env=env)
        if annotated:
            self.git(cwd, "tag", "-a", f"v{version}", "-m", f"v{version}", env=env)
        else:
            self.git(cwd, "tag", f"v{version}", env=env)
        self.git(cwd, "push", "-q", "origin", f"v{version}", env=env)
        return self.git(cwd, "rev-parse", "HEAD")

    def other_clone(self):
        p = os.path.join(self.d, "other")
        self.git(self.d, "clone", "-q", self.remote, p)
        return p

    def deploy(self, answers, *args):
        assert self.env["SCALP_DEPLOY_REPO_DIR"].startswith(self.d), "never the real repo"
        r = subprocess.run([BASH, SCRIPT, *args], input=answers, env=self.env, capture_output=True,
                           text=True, timeout=120)
        return r.returncode, plain(r.stdout + r.stderr)


def plain(s):
    return re.sub(r"\x1b\[[0-9;]*m", "", s)


def release_answers(version, *more):
    # version, targets (1 = ARM + Windows), Linux? n, description, Proceed? y, then the rest
    return "\n".join([version, "1", "n", "", "y", *more]) + "\n"


PIPED_YES = "\n".join(["1", "y", "", "y"] + ["y"] * 8) + "\n"     # the DEF-185 habit: a stream of y's


if not BASH or not os.path.exists(SCRIPT):
    print("deploy-scalp.command or bash missing"); sys.exit(1)

r = subprocess.run([BASH, "-n", SCRIPT], capture_output=True, text=True)
chk("TC-DEPLOY-0001", "the script parses under /bin/bash (macOS bash 3.2)", r.returncode == 0, r.stderr)

# ── a free version releases as before ──
w = World()
rc, out = w.deploy(release_answers("1.2.4", "y", "n"))
tags = w.remote_tags()
ok = (rc == 0 and "refs/tags/v1.2.4" in tags and '"version": "1.2.4"' in w.read(CONF)
      and w.read(STAMP).strip() == "1.2.4" and w.remote_main() == w.head()
      and "[arm] [win]" in w.git(w.work, "log", "-1", "--format=%s") and "release delete" not in w.gh_log()
      and "v1.2.4 is free on origin" in out)
chk("TC-DEPLOY-0002", "a free version: bump commit (both stamps), main pushed, tag pushed, no release deleted",
    ok, out)

# ── DEF-185 replay: another session's release in this same checkout, its build running ──
w = World()
sha = w.release("1.2.4")
w.runs([w.run_row("v1.2.4", sha, status="in_progress", conclusion="")])
before = (w.remote_tags(), w.remote_main(), w.head())
rc, out = w.deploy("1.2.4\n" + PIPED_YES)
after = (w.remote_tags(), w.remote_main(), w.head())
chk("TC-DEPLOY-0003", "DEF-185 replay: tag on origin at HEAD with its build running is refused at the prompt, "
    "even with a stream of piped y's; tag, main and releases untouched",
    rc == 1 and before == after and "release delete" not in w.gh_log() and "already on origin" in out
    and "RUNNING" in out and "Next free version: 1.2.5" in out, out)
chk("TC-DEPLOY-0004", "the refusal says who tagged it and when, and the commit it is on",
    "tagged by Other Session <other@test>" in out and "v1.2.4 [arm] [win]" in out and sha[:7] in out, out)

# same, but the build succeeded (and a lightweight tag)
w = World()
sha = w.release("1.2.4", annotated=False)
w.runs([w.run_row("v1.2.4", sha, conclusion="success")])
before = w.remote_tags()
rc, out = w.deploy("1.2.4\n" + PIPED_YES)
chk("TC-DEPLOY-0005", "tag at HEAD whose build SUCCEEDED (lightweight tag) is refused; nothing deleted",
    rc == 1 and w.remote_tags() == before and "SUCCEEDED" in out and "lightweight" in out
    and "release delete" not in w.gh_log(), out)

# no run found yet (a run takes a few seconds to appear after a tag push)
w = World()
sha = w.release("1.2.4")
rc, out = w.deploy("1.2.4\n" + PIPED_YES)
chk("TC-DEPLOY-0006", "tag at HEAD with no build run found is refused (cannot prove the build failed)",
    rc == 1 and "no build run found" in out and "release delete" not in w.gh_log(), out)

# gh cannot answer
w = World()
sha = w.release("1.2.4")
w.runs([w.run_row("v1.2.4", sha)])
w.flag("gh_fail")
rc, out = w.deploy("1.2.4\n" + PIPED_YES)
chk("TC-DEPLOY-0007", "tag at HEAD when 'gh run list' fails is refused (state unknown)",
    rc == 1 and "cannot be checked" in out and "release delete" not in w.gh_log(), out)

# failed build, but the tag is on another commit (pushed from another checkout; ours is behind)
w = World()
sha = w.release("1.2.4", where=w.other_clone())
w.runs([w.run_row("v1.2.4", sha)])
before = w.remote_tags()
rc, out = w.deploy("1.2.4\n" + PIPED_YES)
chk("TC-DEPLOY-0008", "a FAILED build whose tag is not on HEAD is not a retry: refused, nothing deleted",
    rc == 1 and w.remote_tags() == before and "not a retry" in out and "release delete" not in w.gh_log(), out)

# ── a genuine retry still works ──
w = World()
sha = w.release("1.2.4", who=("This Session", "this@test"))
w.runs([w.run_row("v1.2.4", sha)])
before = w.remote_tags()
rc, out = w.deploy(release_answers("1.2.4", "y", "y", "y"))
chk("TC-DEPLOY-0009", "retry of a FAILED build at HEAD: a piped 'y' at the delete question keeps the tag",
    rc == 0 and w.remote_tags() == before and "RETRY" in out and "Leaving existing tag in place" in out
    and "release delete" not in w.gh_log(), out)
rc, out = w.deploy(release_answers("1.2.4", "v1.2.4", "n"))
after = w.remote_tags()
log = w.gh_log()
chk("TC-DEPLOY-0010", "retry with the tag's name typed: tag and both releases deleted and re-created on the "
    "same commit, no new commit",
    rc == 0 and after != before and "refs/tags/v1.2.4" in after and w.head() == sha and w.remote_main() == sha
    and w.git(w.work, "rev-parse", "v1.2.4^{commit}") == sha
    and "release delete v1.2.4 --yes" in log and "-R anbu101/scalp-releases --cleanup-tag" in log
    and "Tag v1.2.4 pushed" in out, out)

w = World()
sha = w.release("1.2.4", who=("This Session", "this@test"))
w.runs([w.run_row("v1.2.4", sha, conclusion="cancelled")])
rc, out = w.deploy("", "--check", "1.2.4")
chk("TC-DEPLOY-0011", "a CANCELLED build at HEAD counts as a retry (dry run says so)",
    rc == 0 and "as a retry" in out, out)

# a retry with other changes in the working tree would tag a new commit: stop
w = World()
sha = w.release("1.2.4", who=("This Session", "this@test"))
w.runs([w.run_row("v1.2.4", sha)])
w.put("README.md", "changed\n")
before = w.remote_tags()
rc, out = w.deploy(release_answers("1.2.4", "y", "v1.2.4", "n"))
chk("TC-DEPLOY-0012", "a retry with uncommitted changes stops: nothing committed, change left unstaged on disk, "
    "tag kept",
    rc == 1 and w.head() == sha and w.remote_tags() == before and w.read("README.md") == "changed\n"
    and w.git(w.work, "diff", "--cached", "--name-only") == "" and "same commit" in out
    and "release delete" not in w.gh_log(), out)

# ── the version files already at the new version, no tag on origin ──
w = World()
w.put(CONF, w.read(CONF).replace("1.2.3", "1.2.4"))
w.git(w.work, "commit", "-qam", "v1.2.4 bump (another session, not tagged yet)")
w.git(w.work, "push", "-q", "origin", "main")
rc, out = w.deploy("1.2.4\n" + PIPED_YES)
chk("TC-DEPLOY-0013", "version files already at the new version and no failed build to retry: refused at the "
    "prompt, next free number given",
    rc == 1 and "already say v1.2.4" in out and "Next free version: 1.2.5" in out
    and "refs/tags/v1.2.4" not in w.remote_tags(), out)

# ── races while the script runs ──
# another session commits the bump in this checkout while the questions are being answered
w = World()
p = subprocess.Popen([BASH, SCRIPT], cwd=w.d, env=w.env, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                     stderr=subprocess.STDOUT, text=True)
p.stdin.write("1.2.4\n1\nn\n"); p.stdin.flush()
seen = ""
for line in p.stdout:
    seen += line
    if "Markers to embed" in line:
        break
w.release("1.2.4")                                   # lands in the same checkout, tag pushed
w.runs([w.run_row("v1.2.4", w.head(), status="in_progress", conclusion="")])
before = (w.remote_tags(), w.remote_main())
rest, _ = p.communicate("\n" + "\n".join(["y"] * 8) + "\n", timeout=120)
out = plain(seen + rest)
chk("TC-DEPLOY-0014", "a release landing in this checkout during the questions is caught before anything is "
    "written: no commit, push, tag or delete",
    p.returncode == 1 and (w.remote_tags(), w.remote_main()) == before and "release delete" not in w.gh_log()
    and "Checking v1.2.4 on origin again" in out and "already on origin" in out, out)

# another session commits the bump in this checkout between that check and the version write
w = World()
hook = ("cd '%s' && sed -i.bak 's/1.2.3/1.2.4/' %s && rm -f %s.bak && printf '1.2.4\\n' > %s "
        "&& printf '1.2.4\\n' > desktop/src-tauri/%s && git commit -qam 'v1.2.4 other'\n"
        % (w.work, CONF, CONF, STAMP, STAMP))
w.put("mktemp_hook.sh", hook, w.d)
w.put("NOTES.md", "another session's uncommitted file\n")
rc, out = w.deploy(release_answers("1.2.4", "y", "y", "y"))
chk("TC-DEPLOY-0015", "the version file already bumped at write time (even with other files to commit): stop "
    "before commit / push / tag, files unstaged",
    rc == 1 and "already held v1.2.4" in out and "refs/tags/v1.2.4" not in w.remote_tags()
    and w.git(w.work, "log", "-1", "--format=%s") == "v1.2.4 other"
    and w.git(w.work, "diff", "--cached", "--name-only") == "" and os.path.exists(os.path.join(w.work, "NOTES.md")),
    out)

# the tag appears on origin after our main push, right before we tag (another session tags our commit)
w = World()
hookp = os.path.join(w.remote, "hooks", "post-receive")
with open(hookp, "w") as f:
    f.write("#!/bin/bash\nwhile read o n r; do\n  if [ \"$r\" = refs/heads/main ]; then git tag v1.2.4 \"$n\"; fi\n"
            "done\n")
os.chmod(hookp, 0o755)
rc, out = w.deploy(release_answers("1.2.4", "y", "y", "y", "y"))
tags = w.remote_tags()
chk("TC-DEPLOY-0016", "a tag that appears on origin just before tagging is refused, not deleted",
    rc == 1 and "refs/tags/v1.2.4" in tags and "already on origin" in out and "release delete" not in w.gh_log()
    and "Tag v1.2.4 pushed" not in out, out)

# ── the dry run ──
w = World()
sha = w.release("1.2.4")
w.runs([w.run_row("v1.2.4", sha, status="in_progress", conclusion="")])
st0 = (w.remote_tags(), w.head(), w.git(w.work, "status", "--porcelain"), w.git(w.work, "tag", "-l"))
rc1, out1 = w.deploy("", "--check", "1.2.4")
rc2, out2 = w.deploy("", "--check", "v1.2.5")
rc3, out3 = w.deploy("", "--check", "1.2.0")
rc4, out4 = w.deploy("", "--check", "abc")
st1 = (w.remote_tags(), w.head(), w.git(w.work, "status", "--porcelain"), w.git(w.work, "tag", "-l"))
chk("TC-DEPLOY-0017", "--check: taken+running = exit 1 with the reason; free = exit 0; bad input = exit 2; "
    "asks nothing and changes nothing",
    rc1 == 1 and "RUNNING" in out1 and rc2 == 0 and "v1.2.5 can be released now" in out2 and rc4 == 2
    and st0 == st1 and "Press Enter" not in out1 + out2 and "release delete" not in w.gh_log(), (out1, out2, out4))
chk("TC-DEPLOY-0018", "--check: a free number below the highest tag is allowed with a warning",
    rc3 == 0 and "below the highest tag v1.2.4" in out3, out3)

# origin unreadable
w = World()
shutil.rmtree(w.remote)
rc, out = w.deploy("1.2.4\n" + PIPED_YES)
chk("TC-DEPLOY-0019", "origin unreadable: refused at the prompt, nothing written",
    rc == 1 and "Could not read the tags on origin" in out and '"version": "1.2.3"' in w.read(CONF), out)

for d in WORLDS:
    shutil.rmtree(d, ignore_errors=True)
print("\n" + ("ALL DEPLOY TAG GUARD CHECKS PASSED" if F == 0 else f"{F} FAILURES"))
sys.exit(1 if F else 0)
