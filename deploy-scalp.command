#!/usr/bin/env bash
#
# deploy-scalp.command
# ----------------------------------------------------------------------
# Double-click to cut a new Scalp release.
#  - Shows current version from tauri.conf.json
#  - Prompts for the new version
#  - Prompts which TARGETS to build this release (ARM / Windows / Intel)
#    via explicit [arm] [intel] [win] [linux] markers
#  - Updates tauri.conf.json + writes the version stamp (both trees)
#  - Commits ALL changes (git add -A) + pushes to main
#  - Re-uses an existing tag ONLY to retry a failed / cancelled build of
#    HEAD; any other tag on origin is someone's release: refused (DEF-185)
#  - Tags + pushes -> triggers the GitHub Actions build/release workflow
#
# Safe to store and run from anywhere; it cd's into REPO_DIR itself.
#
# Dry run (changes nothing, asks nothing):  ./deploy-scalp.command --check 12.0.79
#   says whether that version can be released now (free, or a retry), and if
#   not, who has its tag, the state of its build and the next free number.
# ----------------------------------------------------------------------

# --- CONFIG: edit these two if your paths ever change -----------------
# ── DEPLOY_TAG_GUARD_20261216 ── SCALP_DEPLOY_REPO_DIR is for scripts/test_deploy_tag_guard.py only
REPO_DIR="${SCALP_DEPLOY_REPO_DIR:-/Users/anbu/dev/scalp-app}"
CONF_REL="desktop/src-tauri/tauri.conf.json"
DEPLOY_BRANCH="main"
# ----------------------------------------------------------------------

set -uo pipefail

# Colors
BOLD='\033[1m'; RED='\033[0;31m'; GREEN='\033[0;32m'; YELLOW='\033[1;33m'; BLUE='\033[0;34m'; NC='\033[0m'

say()   { echo -e "${BLUE}▸${NC} $1"; }
ok()    { echo -e "${GREEN}✓${NC} $1"; }
warn()  { echo -e "${YELLOW}!${NC} $1"; }
err()   { echo -e "${RED}✗${NC} $1"; }

# Keep the Terminal window open on exit so you can read the result
hold() {
  echo
  echo -e "${BOLD}Press Enter to close this window...${NC}"
  read -r _
}
# ── DEPLOY_TAG_GUARD_20261216 ── --check X.Y.Z: the dry run (no window to hold, no screen to clear)
CHECK_ONLY=""
if [[ "${1:-}" == "--check" ]]; then
  CHECK_ONLY="${2:-?}"
else
  trap hold EXIT
  clear
fi
echo -e "${BOLD}=====================================${NC}"
echo -e "${BOLD}     Scalp Release Deployer${NC}"
echo -e "${BOLD}=====================================${NC}"
echo

# --- Sanity checks ----------------------------------------------------
if [[ ! -d "$REPO_DIR" ]]; then
  err "Repo not found: $REPO_DIR"
  exit 1
fi

CONF="$REPO_DIR/$CONF_REL"
if [[ ! -f "$CONF" ]]; then
  err "tauri.conf.json not found: $CONF"
  exit 1
fi

for cmd in git; do
  if ! command -v "$cmd" >/dev/null 2>&1; then
    err "'$cmd' not found in PATH."
    exit 1
  fi
done

cd "$REPO_DIR" || { err "Could not cd into $REPO_DIR"; exit 1; }
export GIT_PAGER=cat
ok "Working in $REPO_DIR"

# ── DEPLOY_TAG_GUARD_20261216 BEGIN ── (DEF-185, TD-254) ───────────────
# A version whose tag is already on origin belongs to a release that exists.
# This script re-uses such a tag ONLY to RETRY: the tag points at HEAD and
# its "Build and Release" run failed or was cancelled. Anything else (a run
# queued / in progress / succeeded, no run found, gh unusable, origin
# unreadable, the tag on another commit) is someone else's release: refuse,
# say who has it and when, and give the next free number. (16 Dec 2026: a
# piped "y" deleted another session's v12.0.78 tag and release mid-build.)
# Asked at the version prompt, again before the version files are written,
# and again right before a tag is deleted.
RELEASE_WORKFLOW="build-release.yml"
ORIGIN_URL=$(git config --get remote.origin.url 2>/dev/null || true)
GH_REPO_SLUG=""
GH_RE='github\.com[:/]([^/]+/[^/]+)$'
if [[ "$ORIGIN_URL" =~ $GH_RE ]]; then
  GH_REPO_SLUG="${BASH_REMATCH[1]%.git}"
fi
TAG_COMMIT=""     # the commit origin's tag points at ("" = origin has no such tag)
RETRY=0           # 1 = this run re-builds that tag: a failed / cancelled build of HEAD
RUN_STATE=""      # the tag's build: active | success | failed | other | none | unknown
RUN_LINE=""

read_conf_version() {
  grep -m1 -E '"version"[[:space:]]*:' "$CONF" \
    | sed -E 's/.*"version"[[:space:]]*:[[:space:]]*"([^"]+)".*/\1/'
}

vsort() { sort -t. -k1,1n -k2,2n -k3,3n; }

ver_lt() {   # $1 < $2 (x.y.z)
  [[ "$1" != "$2" && "$(printf '%s\n%s\n' "$1" "$2" | vsort | head -1)" == "$1" ]]
}

remote_tag_commit() {   # $1 tag -> the commit origin's tag points at ("" = none); rc 1 = origin unreadable
  local out peeled plain
  # both patterns: an annotated tag's commit is only on its peeled "^{}" line
  out=$(git ls-remote --tags origin "refs/tags/$1" "refs/tags/$1^{}" 2>/dev/null) || return 1
  peeled=$(printf '%s\n' "$out" | awk -v r="refs/tags/$1^{}" '$2 == r {print $1}')
  plain=$(printf '%s\n' "$out" | awk -v r="refs/tags/$1" '$2 == r {print $1}')
  printf '%s' "${peeled:-$plain}"
}

highest_tag_version() {   # the highest vX.Y.Z tag on origin or here, without the v
  { git ls-remote --tags --refs origin 2>/dev/null | awk '{sub(/^refs\/tags\//, "", $2); print $2}'
    git tag -l; } | grep -E '^v[0-9]+\.[0-9]+\.[0-9]+$' | sed 's/^v//' | vsort | tail -1
}

next_free_version() {     # one above every tag and above the version files
  printf '%s\n%s\n' "$(highest_tag_version)" "$(read_conf_version)" \
    | grep -E '^[0-9]+\.[0-9]+\.[0-9]+$' | vsort | tail -1 \
    | awk -F. '{printf "%d.%d.%d", $1, $2, $3 + 1}'
}

fmt_epoch() { date -r "$1" '+%d %b %Y %H:%M %Z' 2>/dev/null || date -d "@$1" '+%d %b %Y %H:%M %Z' 2>/dev/null || echo "$1"; }

describe_remote_tag() {   # $1 tag, $2 its commit: who pushed it and when, as far as git can tell
  local tobj tagger
  tobj=$(git ls-remote --tags origin "refs/tags/$1" 2>/dev/null | awk -v r="refs/tags/$1" '$2 == r {print $1}')
  # the tag's objects, without creating or moving any ref and without FETCH_HEAD
  # (another session's `git pull` in this checkout may be reading it)
  git fetch --quiet --no-tags --no-write-fetch-head origin "refs/tags/$1" >/dev/null 2>&1 || true
  if [[ -n "$tobj" && "$(git cat-file -t "$tobj" 2>/dev/null)" == "tag" ]]; then
    tagger=$(git cat-file -p "$tobj" | sed -n 's/^tagger //p' | head -1)
    warn "  tagged by ${tagger% * *} on $(fmt_epoch "$(echo "$tagger" | awk '{print $(NF-1)}')")"
  else
    warn "  a lightweight tag (no tagger recorded)"
  fi
  if git cat-file -e "$2^{commit}" 2>/dev/null; then
    warn "  on commit $(git log -1 --format='%h "%s" (%an, %cd, %cr)' --date=format:'%d %b %Y %H:%M %z' "$2")"
  else
    warn "  on commit ${2:0:8} (not in this checkout)"
  fi
}

tag_run_state() {   # $1 tag, $2 its commit -> RUN_STATE + RUN_LINE
  RUN_STATE="unknown"; RUN_LINE=""
  if ! command -v gh >/dev/null 2>&1; then
    RUN_LINE="gh CLI not found, so the tag's build cannot be checked"; return
  fi
  local rows st co sha created url active="" mine=""
  rows=$(gh run list ${GH_REPO_SLUG:+-R "$GH_REPO_SLUG"} --workflow "$RELEASE_WORKFLOW" --branch "$1" --limit 20 \
           --json status,conclusion,headSha,createdAt,url \
           --jq '.[] | [.status, (.conclusion | if . == null or . == "" then "-" else . end), .headSha, .createdAt, .url] | @tsv' \
           2>/dev/null) || { RUN_LINE="'gh run list' failed (not logged in, or offline), so the tag's build cannot be checked"; return; }
  while IFS=$'\t' read -r st co sha created url; do
    [[ -z "$st" ]] && continue
    if [[ "$st" != "completed" ]]; then active="$st $created $url"; break; fi
    [[ -z "$mine" && "$sha" == "$2" ]] && mine="$co $created $url"
  done <<< "$rows"
  if [[ -n "$active" ]]; then
    read -r st created url <<< "$active"
    RUN_STATE="active"; RUN_LINE="build ${st} (started ${created}) ${url}"; return
  fi
  if [[ -z "$mine" ]]; then
    RUN_STATE="none"; RUN_LINE="no build run found for $1 at ${2:0:8} (a run can take a few seconds to appear)"; return
  fi
  read -r co created url <<< "$mine"
  case "$co" in
    success) RUN_STATE="success" ;;
    failure|cancelled|timed_out|startup_failure) RUN_STATE="failed" ;;
    *) RUN_STATE="other" ;;
  esac
  RUN_LINE="build ${co} (started ${created}) ${url}"
}

guard_tag() {   # $1 version -> 0: tag free (RETRY=0) or a retry (RETRY=1); 1: refused, reason printed
  local tag="v$1" head next
  RETRY=0
  TAG_COMMIT=$(remote_tag_commit "$tag") || {
    err "Could not read the tags on origin (offline?), so ${tag} cannot be checked. Nothing changed."; return 1; }
  [[ -z "$TAG_COMMIT" ]] && return 0
  head=$(git rev-parse HEAD 2>/dev/null)
  tag_run_state "$tag" "$TAG_COMMIT"
  if [[ "$TAG_COMMIT" == "$head" && "$RUN_STATE" == "failed" ]]; then
    RETRY=1
    warn "Tag ${tag} is on origin at HEAD (${head:0:8}); its ${RUN_LINE}"
    warn "This run is a RETRY of that build: it re-creates ${tag} and its releases on the same commit."
    return 0
  fi
  echo
  err "Tag ${tag} is already on origin: that version is taken."
  describe_remote_tag "$tag" "$TAG_COMMIT"
  case "$RUN_STATE" in
    active)  warn "  its build is RUNNING: ${RUN_LINE}" ;;
    success) warn "  its build SUCCEEDED: ${RUN_LINE}" ;;
    failed)  warn "  its ${RUN_LINE}"
             warn "  not a retry: the tag is on ${TAG_COMMIT:0:8}, HEAD is ${head:0:8} (release the new commit as a new version)" ;;
    *)       warn "  ${RUN_LINE}" ;;
  esac
  warn "A tag is re-used only to retry a FAILED or CANCELLED build of HEAD. Nothing changed."
  next=$(next_free_version)
  [[ -n "$next" ]] && echo -e "${BLUE}▸${NC} Next free version: ${BOLD}${next}${NC} (one above every tag)"
  return 1
}

check_new_version() {   # $1 version -> 0: go (free, or RETRY=1); 1: refused
  local hi
  guard_tag "$1" || return 1
  [[ "$RETRY" == "1" ]] && return 0
  if [[ "$(read_conf_version)" == "$1" ]]; then
    echo
    err "The version files already say v$1, and origin has no failed build of v$1 at HEAD to retry."
    err "Another session may be releasing it right now, or an earlier run stopped before tagging. Nothing changed."
    echo -e "${BLUE}▸${NC} Next free version: ${BOLD}$(next_free_version)${NC} (one above every tag)"
    return 1
  fi
  hi=$(highest_tag_version)
  if [[ -n "$hi" ]] && ver_lt "$1" "$hi"; then
    warn "v$1 is below the highest tag v${hi}: installs already on v${hi} will not be offered it."
  fi
  ok "v$1 is free on origin"
}
# ── DEPLOY_TAG_GUARD_20261216 END ──

# --- Read current version ---------------------------------------------
# Match the top-level "version": "x.y.z" line only.
CURRENT_VERSION=$(grep -m1 -E '"version"[[:space:]]*:' "$CONF" \
  | sed -E 's/.*"version"[[:space:]]*:[[:space:]]*"([^"]+)".*/\1/')

if [[ -z "$CURRENT_VERSION" ]]; then
  err "Could not read current version from $CONF_REL"
  exit 1
fi

echo
echo -e "Current version:  ${BOLD}${GREEN}v${CURRENT_VERSION}${NC}"
echo

# ── DEPLOY_TAG_GUARD_20261216 ── the dry run: the version checks below, then stop
if [[ -n "$CHECK_ONLY" ]]; then
  CHECK_ONLY="${CHECK_ONLY#v}"
  if [[ ! "$CHECK_ONLY" =~ ^[0-9]+\.[0-9]+\.[0-9]+$ ]]; then
    err "Usage: deploy-scalp.command --check X.Y.Z"
    exit 2
  fi
  if check_new_version "$CHECK_ONLY"; then
    ok "Dry run: v${CHECK_ONLY} can be released now$([[ "$RETRY" == "1" ]] && echo " (as a retry)"). Nothing changed."
    exit 0
  fi
  exit 1
fi

# --- Prompt for new version -------------------------------------------
read -r -p "$(echo -e "Enter ${BOLD}new${NC} version number (e.g. 6.0.5): ")" NEW_VERSION

# Strip a leading 'v' if the user typed one
NEW_VERSION="${NEW_VERSION#v}"

# Validate: must be x.y.z (numbers)
if [[ ! "$NEW_VERSION" =~ ^[0-9]+\.[0-9]+\.[0-9]+$ ]]; then
  err "Invalid version '$NEW_VERSION'. Expected format: number.number.number (e.g. 6.0.5)"
  exit 1
fi

# ── DEPLOY_TAG_GUARD_20261216 ── the tag must be free on origin, or this is a retry of a
# failed / cancelled build of HEAD. Version files already at the new version and no such
# retry = another session's release (or a run that stopped before tagging): stop.
say "Checking v${NEW_VERSION} on origin"
check_new_version "$NEW_VERSION" || exit 1
PROMPT_RETRY="$RETRY"

TAG="v${NEW_VERSION}"

# --- Prompt: which targets to build this release? ---------------------
# The workflow understands opt-in markers: [arm] [intel] [win] [linux] (VPS_UPDATER_20261208).
# RULE in the workflow: NO markers => builds ALL THREE. So this script must
# ALWAYS emit explicit markers for the chosen targets — never rely on the
# bare default, or "ARM only" would silently become "all three".
#
# Intel is the single most expensive CI job (macOS bills 10x; the Intel job
# alone is ~270 billed minutes). ARM + Windows together are the common case.
echo
echo -e "${BOLD}Select build targets for this release${NC}"
echo -e "  1) ARM + Windows           ${YELLOW}(default — the usual release)${NC}"
echo -e "  2) ARM + Windows + Intel   (full set; ~270 extra CI minutes)"
echo -e "  3) ARM only"
echo -e "  4) Windows only"
echo -e "  5) Intel only"
echo -e "  6) Custom (pick each individually)"
read -r -p "$(echo -e "Choice ${BOLD}[1-6]${NC} (Enter = 1): ")" TARGET_CHOICE
TARGET_CHOICE="${TARGET_CHOICE:-1}"

BUILD_ARM=0; BUILD_INTEL=0; BUILD_WIN=0
case "$TARGET_CHOICE" in
  1) BUILD_ARM=1; BUILD_WIN=1 ;;
  2) BUILD_ARM=1; BUILD_WIN=1; BUILD_INTEL=1 ;;
  3) BUILD_ARM=1 ;;
  4) BUILD_WIN=1 ;;
  5) BUILD_INTEL=1 ;;
  6)
     read -r -p "$(echo -e "Include ${BOLD}ARM${NC} (Apple Silicon)? [Y/n]: ")" A
     [[ ! "$A" =~ ^[Nn]$ ]] && BUILD_ARM=1
     read -r -p "$(echo -e "Include ${BOLD}Windows${NC}? [Y/n]: ")" W
     [[ ! "$W" =~ ^[Nn]$ ]] && BUILD_WIN=1
     read -r -p "$(echo -e "Include ${BOLD}Intel${NC} (expensive)? [y/N]: ")" I
     [[ "$I" =~ ^[Yy]$ ]] && BUILD_INTEL=1
     ;;
  *)
     err "Invalid choice '$TARGET_CHOICE'. Expected 1-6."
     exit 1
     ;;
esac

# ── VPS_UPDATER_20261208 ── the Linux package for VPS installs (cheap: ~5 Linux CI minutes)
BUILD_LINUX=0
read -r -p "$(echo -e "Also build the ${BOLD}Linux (VPS)${NC} package? [Y/n]: ")" L
[[ ! "$L" =~ ^[Nn]$ ]] && BUILD_LINUX=1

# At least one target is required, else the release would be empty.
if [[ "$BUILD_ARM" == "0" && "$BUILD_INTEL" == "0" && "$BUILD_WIN" == "0" && "$BUILD_LINUX" == "0" ]]; then
  err "No build targets selected — that would produce an empty release. Aborting."
  exit 1
fi

# Assemble the explicit marker string. ALWAYS emit markers for the chosen
# targets so the workflow never falls back to its "no markers = all three".
MARKERS=""
[[ "$BUILD_ARM"   == "1" ]] && MARKERS="${MARKERS} [arm]"
[[ "$BUILD_INTEL" == "1" ]] && MARKERS="${MARKERS} [intel]"
[[ "$BUILD_WIN"   == "1" ]] && MARKERS="${MARKERS} [win]"
[[ "$BUILD_LINUX" == "1" ]] && MARKERS="${MARKERS} [linux]"
MARKERS="${MARKERS# }"   # trim leading space

# Keep INCLUDE_INTEL for the existing summary/footer logic below.
INCLUDE_INTEL=$BUILD_INTEL

ok "Targets: ARM=$([[ $BUILD_ARM == 1 ]] && echo yes || echo no)  Windows=$([[ $BUILD_WIN == 1 ]] && echo yes || echo no)  Intel=$([[ $BUILD_INTEL == 1 ]] && echo yes || echo no)  Linux=$([[ $BUILD_LINUX == 1 ]] && echo yes || echo no)"
warn "Markers to embed: ${MARKERS}"

# --- Prompt for an optional commit description ------------------------
echo
read -r -p "$(echo -e "Enter a short ${BOLD}description${NC} for this release (optional, press Enter to skip): ")" DESC

# Build the COMMIT message: tag alone, or "tag — description", then the
# explicit build markers. The workflow reads markers from the COMMIT message
# (reliable in CI); the tag annotation carries them too as a fallback.
if [[ -n "$DESC" ]]; then
  COMMIT_MSG="${TAG} — ${DESC}"
else
  COMMIT_MSG="${TAG}"
fi
COMMIT_MSG="${COMMIT_MSG} ${MARKERS}"

# Tag annotation message: same content, markers on their own line as fallback.
TAG_MSG="${TAG} ${DESC:+— ${DESC}}
${MARKERS}"

echo
echo -e "About to deploy:  ${BOLD}${YELLOW}${TAG}${NC}   (was v${CURRENT_VERSION})"
echo -e "Commit message:   ${BOLD}${COMMIT_MSG}${NC}"
echo -e "ARM build:        $([[ $BUILD_ARM   == 1 ]] && echo -e "${BOLD}${GREEN}INCLUDED${NC}" || echo -e "${BOLD}${YELLOW}skipped${NC}")"
echo -e "Windows build:    $([[ $BUILD_WIN   == 1 ]] && echo -e "${BOLD}${GREEN}INCLUDED${NC}" || echo -e "${BOLD}${YELLOW}skipped${NC}")"
echo -e "Intel build:      $([[ $BUILD_INTEL == 1 ]] && echo -e "${BOLD}${GREEN}INCLUDED${NC}" || echo -e "${BOLD}${YELLOW}skipped${NC}")"
echo -e "Linux (VPS):      $([[ $BUILD_LINUX == 1 ]] && echo -e "${BOLD}${GREEN}INCLUDED${NC}" || echo -e "${BOLD}${YELLOW}skipped${NC}")"
read -r -p "$(echo -e "Proceed? [y/N]: ")" CONFIRM
if [[ ! "$CONFIRM" =~ ^[Yy]$ ]]; then
  warn "Cancelled. No changes made."
  exit 0
fi

# --- Confirm we're on the right branch --------------------------------
CURRENT_BRANCH=$(git rev-parse --abbrev-ref HEAD 2>/dev/null)
if [[ "$CURRENT_BRANCH" != "$DEPLOY_BRANCH" ]]; then
  warn "You are on branch '$CURRENT_BRANCH', not '$DEPLOY_BRANCH'."
  read -r -p "$(echo -e "Switch to ${DEPLOY_BRANCH} and continue? [y/N]: ")" SW
  if [[ "$SW" =~ ^[Yy]$ ]]; then
    git checkout "$DEPLOY_BRANCH" || { err "Failed to checkout $DEPLOY_BRANCH"; exit 1; }
    ok "Switched to $DEPLOY_BRANCH"
  else
    warn "Cancelled."
    exit 0
  fi
fi

# ── DEPLOY_TAG_GUARD_20261216 ── asked again before anything is written: while the questions
# above were answered, another session may have tagged this version, or committed its
# version bump in this same checkout (or the branch changed).
say "Checking ${TAG} on origin again"
check_new_version "$NEW_VERSION" || exit 1
if [[ "$RETRY" != "$PROMPT_RETRY" ]]; then
  err "${TAG} on origin changed while the questions were answered. Nothing changed; run the script again."
  exit 1
fi

# --- Update tauri.conf.json version (in place, top-level only) --------
say "Updating $CONF_REL -> v${NEW_VERSION}"

# Use a temp file + precise awk. Only the FIRST "version": line is changed.
TMP="$(mktemp)"
awk -v newv="$NEW_VERSION" '
  !done && /"version"[[:space:]]*:/ {
    sub(/"version"[[:space:]]*:[[:space:]]*"[^"]+"/, "\"version\": \"" newv "\"")
    done=1
  }
  { print }
' "$CONF" > "$TMP" && mv "$TMP" "$CONF"

# Verify the write
WROTE=$(grep -m1 -E '"version"[[:space:]]*:' "$CONF" \
  | sed -E 's/.*"version"[[:space:]]*:[[:space:]]*"([^"]+)".*/\1/')
if [[ "$WROTE" != "$NEW_VERSION" ]]; then
  err "Version update failed — file still shows '$WROTE'. Aborting before any git changes."
  exit 1
fi
ok "tauri.conf.json now at v${WROTE}"

# --- Stamp the version into the backend so the app knows its own version --
# version_check.py reads backend/app/version_stamp.txt. Writing it here, at
# build time, means the real version travels INSIDE the bundled backend/
# resources (tauri.conf.json's "resources": ["backend"]). Both trees.
STAMP_REL_SRC="backend/app/version_stamp.txt"
STAMP_REL_TAURI="desktop/src-tauri/backend/app/version_stamp.txt"
for stamp in "$REPO_DIR/$STAMP_REL_SRC" "$REPO_DIR/$STAMP_REL_TAURI"; do
  mkdir -p "$(dirname "$stamp")" 2>/dev/null || true
  if printf "%s\n" "$NEW_VERSION" > "$stamp" 2>/dev/null; then
    ok "Version stamp written: $stamp ($NEW_VERSION)"
  else
    warn "Could not write version stamp at $stamp (non-fatal; nudge falls back to fail-open)"
  fi
done

# --- Show what will be committed, then commit ALL (git add -A) ---------
echo
say "Staging ALL changes (git add -A)"
git add -A

# ── DEPLOY_TAG_GUARD_20261216 ── a new version must change tauri.conf.json in this commit. If it
# does not, the file already held v${NEW_VERSION}: someone else's release commit (DEF-185:
# "No changes to commit" -> straight on to the tag-delete question). A retry is the reverse:
# it re-builds the SAME commit, so it must have nothing to commit.
if [[ "$RETRY" != "1" ]] && git diff --cached --quiet -- "$CONF_REL"; then
  git reset >/dev/null 2>&1
  err "$CONF_REL already held v${NEW_VERSION} before this run wrote it: another session has"
  err "probably committed this release. Stopping before any commit, push or tag (unstaged again)."
  echo -e "${BLUE}▸${NC} Next free version: ${BOLD}$(next_free_version)${NC} (one above every tag)"
  exit 1
fi
if [[ "$RETRY" == "1" ]] && ! git diff --cached --quiet; then
  echo
  git --no-pager diff --cached --stat
  git reset >/dev/null 2>&1
  err "A retry re-builds ${TAG} on the same commit, but the changes above would make a new one."
  err "Release them as a new version ($(next_free_version)), or set them aside and run again. Nothing committed (unstaged again)."
  exit 1
fi

# Show the user exactly what's about to be committed.
if git diff --cached --quiet; then
  ok "Nothing to commit: this retry re-builds ${TAG} on HEAD ($(git rev-parse --short HEAD))."
else
  echo
  echo -e "${BOLD}The following changes will be committed:${NC}"
  echo "-----------------------------------------------"
  git --no-pager diff --cached --stat
  echo "-----------------------------------------------"
  echo
  read -r -p "$(echo -e "Commit ALL of the above as '${TAG}'? [y/N]: ")" COMMIT_OK
  if [[ ! "$COMMIT_OK" =~ ^[Yy]$ ]]; then
    warn "Commit cancelled. Unstaging changes (git reset) and exiting."
    warn "Your files are untouched on disk; nothing was committed or pushed."
    git reset >/dev/null 2>&1
    exit 0
  fi
  git commit -m "${COMMIT_MSG}" || { err "git commit failed"; exit 1; }
  ok "Committed: ${COMMIT_MSG}"
fi

say "Pushing to origin/${DEPLOY_BRANCH}"
git push origin "$DEPLOY_BRANCH" || { err "git push failed"; exit 1; }
ok "Pushed to ${DEPLOY_BRANCH}"

# --- Handle existing tag (retry of a failed build) --------------------
# ── DEPLOY_TAG_GUARD_20261216 ── origin is asked once more right here: the tag may have appeared
# since the prompt (another session), or the retry's build may have been re-run meanwhile.
# Only a retry (its tag on HEAD, its build failed / cancelled) ever reaches the delete, and
# the answer is the tag's name, so a piped "y" meant for another question cannot (DEF-185).
TAG_EXISTS_LOCAL=$(git tag --list "$TAG")
guard_tag "$NEW_VERSION" || exit 1
TAG_EXISTS_REMOTE="$TAG_COMMIT"
if [[ "$RETRY" != "$PROMPT_RETRY" ]]; then
  err "${TAG} on origin changed since the version prompt. Nothing tagged; run the script again."
  exit 1
fi

if [[ -n "$TAG_EXISTS_REMOTE" ]]; then
  echo
  warn "Retry: ${TAG} and its releases (scalp-app, scalp-releases) will be DELETED and re-created on HEAD."
  read -r -p "$(echo -e "Type ${BOLD}${TAG}${NC} to delete and re-create it (anything else keeps it): ")" REUSE
  if [[ "$REUSE" != "$TAG" ]]; then
    warn "Leaving existing tag in place. Nothing tagged. Exiting."
    exit 0
  fi
  guard_tag "$NEW_VERSION" || exit 1     # still a failed build of HEAD, right before the delete
  if [[ "$RETRY" != "1" ]]; then
    err "${TAG} is no longer a failed build of HEAD. Nothing deleted."
    exit 1
  fi
elif [[ -n "$TAG_EXISTS_LOCAL" ]]; then
  echo
  warn "Tag ${TAG} exists only in this checkout (never reached origin)."
  read -r -p "$(echo -e "Delete the local tag and re-create it on HEAD? [y/N]: ")" REUSE
  if [[ ! "$REUSE" =~ ^[Yy]$ ]]; then
    warn "Leaving existing tag in place. Nothing tagged. Exiting."
    exit 0
  fi
fi

if [[ -n "$TAG_EXISTS_LOCAL" ]]; then
  say "Deleting local tag ${TAG}"
  git tag -d "$TAG" || warn "Could not delete local tag (continuing)"
fi

if [[ -n "$TAG_EXISTS_REMOTE" ]]; then     # only a verified retry gets here (above)
  say "Deleting remote tag ${TAG}"
  git push origin ":refs/tags/${TAG}" || warn "Could not delete remote tag (continuing)"

  # Delete the GitHub release too, if gh is available + authenticated
  # >>> AUTO_UPDATER_20260821 BEGIN (retry also cleans scalp-releases) <
  # The updater endpoint reads anbu101/scalp-releases — a stale release
  # there for this tag could leave old .sig / latest-*.json assets behind
  # on retry, so delete the tag's release in BOTH repos, not just scalp-app.
  if command -v gh >/dev/null 2>&1 && gh auth status >/dev/null 2>&1; then
    say "Deleting GitHub release ${TAG} in scalp-app (if any)"
    gh release delete "$TAG" --yes ${GH_REPO_SLUG:+-R "$GH_REPO_SLUG"} >/dev/null 2>&1 && ok "scalp-app release deleted" || warn "No scalp-app release to delete (or delete skipped)"
    say "Deleting GitHub release ${TAG} in scalp-releases (if any)"
    gh release delete "$TAG" --yes -R anbu101/scalp-releases --cleanup-tag >/dev/null 2>&1 && ok "scalp-releases release + tag deleted" || warn "No scalp-releases release to delete (or delete skipped)"
  else
    warn "gh CLI not available/authenticated — skipping GitHub release delete."
    warn "If a release named ${TAG} exists in scalp-app OR scalp-releases, delete it"
    warn "manually on GitHub before retrying, or the new build may publish stale updater assets."
  fi
  # >>> AUTO_UPDATER_20260821 END <
fi

# --- Tag + push -> triggers the workflow ------------------------------
# Annotated tag (-m). The build markers are read primarily from the COMMIT
# message by the workflow (reliable in CI); the tag annotation carries them
# too as a fallback.
echo
say "Creating annotated tag ${TAG}"
git tag -a "$TAG" -m "${TAG_MSG}" || { err "git tag failed"; exit 1; }

say "Pushing tag ${TAG} (this starts the GitHub Actions build)"
git push origin "$TAG" || { err "git push tag failed"; exit 1; }

echo
ok "Tag ${TAG} pushed. The build workflow is now running."
if [[ "$INCLUDE_INTEL" == "1" ]]; then
  ok "Intel build is INCLUDED in this run."
else
  warn "Intel build SKIPPED. To add Intel later: build locally, then drag the"
  warn "  Scalp-${TAG}-intel.dmg onto the GitHub release's edit page."
fi
echo
echo -e "${BOLD}Next steps:${NC}"
echo -e "  • Build takes ~20 min (ARM + Windows), ~30 min if Intel included."
echo -e "  • Watch progress:  GitHub repo → Actions tab"
echo -e "  • Download installers when done:  GitHub repo → Releases"
echo

# Offer to open the Actions page in the browser
REMOTE_URL=$(git config --get remote.origin.url 2>/dev/null)
# Normalise git@github.com:user/repo.git  OR  https://github.com/user/repo.git
SLUG=$(echo "$REMOTE_URL" | sed -E 's#(git@github.com:|https://github.com/)##; s#\.git$##')
if [[ -n "$SLUG" ]]; then
  ACTIONS_URL="https://github.com/${SLUG}/actions"
  read -r -p "$(echo -e "Open ${BOLD}${ACTIONS_URL}${NC} in browser? [Y/n]: ")" OPEN
  if [[ ! "$OPEN" =~ ^[Nn]$ ]]; then
    open "$ACTIONS_URL" 2>/dev/null || warn "Could not open browser."
  fi
fi

ok "Done."