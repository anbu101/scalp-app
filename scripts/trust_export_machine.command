#!/bin/bash
# Scalp Terminal: one-off export of this Mac's trading records (the Mac LIVE month), for Anbu.
# ── TRUST_RESCUE_KIT_20261217 ── (TD-274, phase P0 of the backtest-trust design TD-273)
#
# What it does
#   Copies the app's trading records from 5 Nov 2026 to today out of ~/.scalp-app into ONE archive on the
#   Desktop. It only READS ~/.scalp-app: it changes nothing there, and the app may stay open (best after
#   17:00 or at a weekend, when the recorder is idle).
#
# What it never copies
#   zerodha/, angelone/, license/, config/, relay_config.json, telegram_config.json, telegram_chat_history.json,
#   app_settings.json, setup_state.json, backend.log, the Fleet / Dhan / AI session files in state/, database
#   backups, and no market-data bars (only the recorder's small config and status tables). It reads the Kite
#   and Angel One profile, the Telegram settings and the logs ONLY to learn this account's client id, name and
#   chat ids, so that every copy can hide them; those files themselves never leave.
#
# How every copy is cleaned
#   The client id, name and chat ids become <hidden> wherever they stand: also inside escaped text (after a
#   \n, a \u000a, a %22) and in any letter case; database cells are cleaned one SQL string at a time, so an
#   apostrophe or a number in a numeric column cannot break a row. Bot tokens, licence keys, JWTs and Kite's
#   'entity account-…' text are hidden everywhere. Logs also lose every value of a key that names a secret
#   (token, secret, password, api key, TOTP, Authorization …), user / client / chat ids and 'Connected as …'.
#   Strategy settings are otherwise untouched, so they stay exactly as saved.
#   No Kite client id found on this Mac (no Kite profile, nothing in the logs): it asks for it; with no answer,
#   every word shaped like a client id (2-4 capitals and 3-6 digits) is hidden instead, and the receipt says so.
#   Then a last check reads every copy again, databases as decoded rows: a copy that still holds one of those
#   values or token shapes is left out (and the receipt says so). Without /usr/bin/perl nothing is rewritten:
#   logs are left out and every other copy is kept only if that last check finds nothing in it.
#
# How to run (once)
#   Open Terminal and type:   bash ~/Downloads/trust_export_machine.command
#   (double-clicking works too when macOS allows it; if it refuses, use the Terminal line).
#
# Result
#   ~/Desktop/scalp-rescue-<this Mac>-<date-time>.tar.gz and a .sha256 file next to it (or ~/scalp-rescue/
#   when the Desktop cannot be written). Send both to Anbu (AirDrop, WhatsApp as a document, or Drive).
#
# Optional settings (for tests): SCALP_RESCUE_APP (default ~/.scalp-app), SCALP_RESCUE_OUT (default ~/Desktop),
#   SCALP_RESCUE_FROM / SCALP_RESCUE_TO (YYYY-MM-DD), SCALP_RESCUE_NO_OPEN=1 (no Finder window, no pause, no
#   question), SCALP_RESCUE_PERL (path; empty = behave as if perl were missing).
set -u
umask 077
export LC_ALL=C

KIT="TRUST_RESCUE_KIT_20261217"
APP="${SCALP_RESCUE_APP:-$HOME/.scalp-app}"
OUT="${SCALP_RESCUE_OUT:-$HOME/Desktop}"
FROM="${SCALP_RESCUE_FROM:-2026-11-05}"
TO="${SCALP_RESCUE_TO:-$(date +%Y-%m-%d)}"
SQL=/usr/bin/sqlite3
[ -x "$SQL" ] || SQL="$(command -v sqlite3 || true)"
PERL="${SCALP_RESCUE_PERL-/usr/bin/perl}"
if [ -n "$PERL" ] && [ ! -x "$PERL" ]; then PERL="$(command -v perl || true)"; fi
ASK=1
[ "${SCALP_RESCUE_NO_OPEN:-0}" = "1" ] && ASK=0
[ -t 0 ] || ASK=0

say() { printf '%s\n' "$*"; }
pause_end() {
    if [ "$ASK" = "1" ]; then
        printf '\nPress Return to close this window. '
        read -r _ || true
    fi
}
fail() { say ""; say "✗ $*"; say "  Nothing was changed in $APP."; pause_end; exit 1; }

say "Scalp Terminal — trading-records export ($KIT)"
say "  reading: $APP   days: $FROM to $TO"
[ -d "$APP" ] || fail "No app data folder at $APP."
[ -n "$SQL" ] || fail "sqlite3 is missing (it ships with macOS at /usr/bin/sqlite3)."
case "$FROM$TO" in *[!0-9-]*) fail "FROM/TO must be YYYY-MM-DD." ;; esac

HOSTNAME_SAFE="$(scutil --get LocalHostName 2>/dev/null || hostname -s 2>/dev/null || echo mac)"
HOSTNAME_SAFE="$(printf '%s' "$HOSTNAME_SAFE" | tr -c 'A-Za-z0-9-' '-' | cut -c1-32)"
STAMP="$(date +%Y%m%d-%H%M%S)"
NAME="scalp-rescue-$HOSTNAME_SAFE-$STAMP"
WORK="$(mktemp -d "${TMPDIR:-/tmp}/scalp-rescue.XXXXXX")" || fail "Could not make a temporary folder."
FREE_KB="$(df -k "$WORK" 2>/dev/null | awk 'NR==2 {print $4}')"
if [ -n "$FREE_KB" ] && [ "$FREE_KB" -lt 1048576 ]; then
    rm -rf "$WORK"; fail "Less than 1 GB free on this Mac; free some space and run it again."
fi
trap 'rm -rf "$WORK"' EXIT
ST="$WORK/$NAME"
mkdir -p "$ST" || fail "Could not write to the temporary folder."
RECEIPT="$ST/RECEIPT.txt"
NOTES="$WORK/notes.txt"
ROWS="$WORK/rows.txt"
: > "$NOTES"
: > "$ROWS"
note() { printf '%s\n' "$*" >> "$NOTES"; say "  $*"; }

in_range() {   # $1 = YYYY-MM-DD
    case "$1" in [0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]) ;; *) return 1 ;; esac
    if [[ "$1" < "$FROM" ]] || [[ "$1" > "$TO" ]]; then return 1; fi
    return 0
}

# ── what to hide: this account's client id, name and chat ids (read here, never copied) ─────────────────
VALS="$WORK/values.txt"        # every value to hide, one per line (temp folder only, removed at exit)
TXT="$WORK/values_txt.txt"     # the text ones (and their JSON-escaped forms): fixed strings for the last check
NUMERE="$WORK/values_num.ere"  # the numeric ones as patterns (a digit never glued on, escapes allowed before)
TOKERE="$WORK/tokens.ere"      # token shapes, always checked
SHAPEERE="$WORK/shape.ere"     # client-id shape, checked only when no client id is known
: > "$VALS"
grab() {   # grab FILE KEY-REGEX -> the string or number values of matching JSON keys (still JSON-escaped)
    [ -f "$1" ] || return 0
    grep -oE "\"($2)\"[[:space:]]*:[[:space:]]*(\"([^\"\\\\]|\\\\.)*\"|-?[0-9]+)" "$1" 2>/dev/null \
        | sed -E 's/^"[^"]*"[[:space:]]*:[[:space:]]*//; s/^"//; s/"$//'
}
jdecode() {   # JSON string escapes -> text (\uXXXX as UTF-8, \" \\ \/); without perl the text stays as it is
    if [ -n "$PERL" ]; then
        "$PERL" -CS -pe 's/\\u([0-9a-fA-F]{4})/chr(hex($1))/ge; s/\\(["\\\/])/$1/g' 2>/dev/null
    else
        cat
    fi
}
tidy() {   # trim, drop a leading '-', keep values of 5+ characters
    while IFS= read -r v; do
        v="$(printf '%s' "$v" | sed -E 's/^[[:space:]]+//; s/[[:space:]]+$//')"
        case "$v" in -[0-9]*) v="${v#-}" ;; esac
        [ "${#v}" -ge 5 ] && printf '%s\n' "$v"
    done
}
LOGS_ALL="$WORK/logs_list.txt"
find "$APP/logs" -maxdepth 1 -type f \( -name '*.log' -o -name '*.log.*' \) 2>/dev/null > "$LOGS_ALL"
CID_SRC=""
CID_PROFILE="$(grab "$APP/zerodha/profile.json" 'user_id' | jdecode | tidy)"
[ -n "$CID_PROFILE" ] && CID_SRC="the Kite profile"
CID_LOGS="$(tr '\n' '\0' < "$LOGS_ALL" | xargs -0 grep -h -o -a -E 'entity account-[A-Za-z0-9]{4,12}' 2>/dev/null \
            | sed 's/^entity account-//' | tr 'a-z' 'A-Z' | sort -u | tidy)"
[ -z "$CID_SRC" ] && [ -n "$CID_LOGS" ] && CID_SRC="the day logs (Kite's RMS text)"
NAME_LOGS="$(tr '\n' '\0' < "$LOGS_ALL" | xargs -0 grep -h -o -a -E '\[ZERODHA\] Connected as [^[:cntrl:]]{3,60}' 2>/dev/null \
            | sed 's/^\[ZERODHA\] Connected as //' | sort -u | tidy)"
CID_TYPED=""
if [ -z "$CID_SRC" ] && [ "$ASK" = "1" ]; then
    say ""
    say "  Your Zerodha client id (like AB1234) is not saved on this Mac. Type it and press Return, so that every"
    say "  copy hides it (it is not stored anywhere), or just press Return to hide every word shaped like one."
    printf '  Client id: '
    read -r CID_TYPED || CID_TYPED=""
    CID_TYPED="$(printf '%s' "$CID_TYPED" | tr -d '[:space:]' | tr 'a-z' 'A-Z')"
    case "$CID_TYPED" in *[!A-Z0-9]*) CID_TYPED="" ;; esac
    [ "${#CID_TYPED}" -ge 4 ] && CID_SRC="typed in" || CID_TYPED=""
fi
SHAPE=0
[ -n "$CID_SRC" ] || SHAPE=1
{
    printf '%s\n' "$CID_PROFILE" "$CID_LOGS" "$NAME_LOGS"
    [ -n "$CID_TYPED" ] && printf '%s\n' "$CID_TYPED"
    grab "$APP/zerodha/profile.json" 'user_name|user_shortname|email' | jdecode
    grab "$APP/angelone/credentials.json" 'client_code|client_id' | jdecode
    grab "$APP/angelone/session.json" 'client_code|client_id|clientcode' | jdecode
    grab "$APP/telegram_config.json" '[A-Za-z_]*chat[A-Za-z_]*' | jdecode
    if [ -f "$APP/telegram_config.json" ]; then
        # chat id lists ("chat_ids": [..]): every number of 6+ digits inside them
        grep -oE '"[A-Za-z_]*chat[A-Za-z_]*"[[:space:]]*:[[:space:]]*\[[^]]*\]' "$APP/telegram_config.json" 2>/dev/null \
            | grep -oE -- '-?[0-9]{6,15}'
    fi
} | tidy | sort -u > "$VALS"
NVALS="$(wc -l < "$VALS" | tr -d ' ')"
NCHAT="$({ grab "$APP/telegram_config.json" '[A-Za-z_]*chat[A-Za-z_]*'
           grep -oE '"[A-Za-z_]*chat[A-Za-z_]*"[[:space:]]*:[[:space:]]*\[[^]]*\]' "$APP/telegram_config.json" 2>/dev/null \
               | grep -oE -- '-?[0-9]{6,15}'; } | tidy | grep -E '^[0-9]+$' | sort -u | wc -l | tr -d ' ')"
# text values for the last check: as written, and (with perl) JSON-escaped (ü), as files keep them
{
    grep -vE '^[0-9]+$' "$VALS"
    if [ -n "$PERL" ]; then
        grep -vE '^[0-9]+$' "$VALS" | "$PERL" -CS -ne 'chomp; my $j = $_; $j =~ s/([^\x00-\x7f])/sprintf("\\u%04x", ord($1))/ge;
            print "$j\n" if $j ne $_' 2>/dev/null
    fi
} | sort -u > "$TXT"
grep -E '^[0-9]+$' "$VALS" | sed -E 's/^/(^|[^0-9]|\\\\u[0-9A-Fa-f]{4}|%[0-9A-Fa-f]{2})/; s/$/([^0-9]|$)/' > "$NUMERE"
printf '%s\n' '[0-9]{6,12}:[A-Za-z0-9_-]{30,}' 'SCLP(-[A-Z0-9]{4}){3,}' \
    'eyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\.' 'entity account-[A-Za-z0-9]{3,}' > "$TOKERE"
printf '%s\n' '(^|[^A-Za-z0-9]|\\u[0-9A-Fa-f]{4}|\\[nrt]|%[0-9A-Fa-f]{2})[A-Z]{2,4}[0-9]{3,6}([^A-Za-z0-9]|$)' > "$SHAPEERE"
if [ "$SHAPE" = "1" ]; then
    note "no Kite client id found on this Mac: every word shaped like a client id (2-4 capitals, 3-6 digits) is hidden"
fi
[ "$NVALS" -gt 0 ] || note "no client id / name / chat id found to hide (no Kite profile, logs or Telegram settings)"

# clean FILE-IN FILE-OUT MODE: log = every rule; data = account values + token shapes only; sql = data, one
# SQL string literal at a time (a number outside a string becomes the string '<hidden>').
clean() {
    if [ -z "$PERL" ]; then cp -p "$1" "$2"; return $?; fi
    SCALP_RESCUE_VALS="$VALS" SCALP_RESCUE_MODE="$3" SCALP_RESCUE_SHAPE="$SHAPE" "$PERL" -e '
        use strict; use warnings; no warnings "utf8";
        my $mode = $ENV{SCALP_RESCUE_MODE};
        my (@v, @num, @txt);
        if (open(my $fh, "<", $ENV{SCALP_RESCUE_VALS})) { while (<$fh>) { chomp; push @v, $_ if length($_) >= 5 } }
        for my $x (@v) {
            if ($x =~ /^[0-9]+$/) { push @num, quotemeta($x); next }
            push @txt, quotemeta($x);
            # the JSON-escaped form of a name with letters outside ASCII (json.dump writes ü)
            my $c = $x; utf8::decode($c);
            (my $j = $c) =~ s/([^\x00-\x7f])/sprintf("\\u%04x", ord($1))/ge;
            push @txt, quotemeta($j) if $j ne $c;
        }
        my $pre = q{(?:(?<![0-9])|(?<=\\\\u[0-9A-Fa-f]{4})|(?<=%[0-9A-Fa-f]{2}))};
        my $num = @num ? qr/${pre}-?(?:@{[join("|", @num)]})(?![0-9])/ : undef;
        my $bare = @num ? qr/(?<![0-9.])-?(?:@{[join("|", @num)]})(?![0-9.])/ : undef;
        my $txt = @txt ? qr/(?:@{[join("|", @txt)]})/i : undef;
        my $shape = $ENV{SCALP_RESCUE_SHAPE} eq "1"
            ? qr/(?:(?<![A-Za-z0-9])|(?<=\\\\u[0-9A-Fa-f]{4})|(?<=\\\\[nrt])|(?<=%[0-9A-Fa-f]{2}))[A-Z]{2,4}[0-9]{3,6}(?![A-Za-z0-9])/
            : undef;
        my $key = qr/(?:(?<!instrument_)token|secret|passw(?:or)?d|api_?key|totp|authorization|auth_token|x-scalp-key|x-admin-secret|credential)/i;
        sub mask {
            my ($l, $log) = @_;
            $l =~ s/(?<!\d)\d{6,12}:[A-Za-z0-9_-]{30,}/<hidden>/g;
            $l =~ s/\bSCLP(?:-[A-Z0-9]{4}){3,}\b/<licence>/g;
            $l =~ s/eyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]*/<hidden>/g;
            $l =~ s/(entity account-)[A-Za-z0-9]+/$1<hidden>/gi;
            if ($log) {
                # an all-digit value under a plain *token key is a Kite instrument token (public): kept
                $l =~ s#(["\x27]?([A-Za-z0-9_\-]*${key}[A-Za-z0-9_\-]*)["\x27]?\s*[:=]\s*["\x27]?)((?:(?:Bearer|token|enctoken)\s+)?([^\s"\x27,&}\]);]{4,}))#
                    my ($p, $k, $all, $v) = ($1, $2, $3, $4);
                    ($v =~ /^[0-9]+$/ && $k !~ /secret|passw|totp|api_?key|auth|credential/i) ? "$p$all" : "$p<hidden>"#ge;
                $l =~ s/\b(user_?id|client_?id|chat_?id|client_?code|user_?name)(["\x27]?\s*[:=]\s*["\x27]?)[^\s"\x27,&}\]]{2,}/$1$2<hidden>/gi;
                $l =~ s/(Connected as )[^\r\n]+/$1<hidden>/g;
            }
            $l =~ s/$num/<hidden>/g if defined $num;
            $l =~ s/$txt/<hidden>/g if defined $txt;
            $l =~ s/$shape/<hidden>/g if defined $shape;
            return $l;
        }
        if ($mode eq "sql") {
            # the whole dump at once: an older sqlite3 writes a newline inside a string as it is
            local $/; my $l = <STDIN>; $l = "" unless defined $l;
                $l =~ s{(\x27(?:[^\x27]++|\x27\x27)*+\x27)|([^\x27]+)}{
                    if (defined $1) {
                        my $c = substr($1, 1, -1); $c =~ s/\x27\x27/\x27/g;
                        $c = mask($c, 0); $c =~ s/\x27/\x27\x27/g; "\x27$c\x27";
                    } else {
                        my $b = $2; $b =~ s/$bare/\x27<hidden>\x27/g if defined $bare; $b;
                    }
                }ge;
            print $l;
        } else {
            while (my $l = <STDIN>) { print mask($l, $mode eq "log") }
        }' < "$1" > "$2"
}
# residual FILE -> 0 when none of the values and no token shape is in it (no boundaries for text values)
residual_ok() {
    if [ -s "$TXT" ] && grep -a -i -q -F -f "$TXT" "$1" 2>/dev/null; then return 1; fi
    if [ -s "$NUMERE" ] && grep -a -q -E -f "$NUMERE" "$1" 2>/dev/null; then return 1; fi
    if grep -a -i -q -E -f "$TOKERE" "$1" 2>/dev/null; then return 1; fi
    if [ "$SHAPE" = "1" ] && grep -a -q -E -f "$SHAPEERE" "$1" 2>/dev/null; then return 1; fi
    return 0
}
# take SRC DST MODE: clean + last check; a copy that still holds a value is left out
take() {   # take SRC DST MODE [LABEL]
    local src="$1" dst="$2" mode="$3" rel="${4:-${1#$APP/}}"
    mkdir -p "$(dirname "$dst")"
    if [ "$mode" = "log" ] && [ -z "$PERL" ]; then
        return 1
    fi
    if ! clean "$src" "$dst" "$mode" 2>>"$WORK/err.txt"; then
        rm -f "$dst"; note "FAILED to copy $rel (left out)"; return 1
    fi
    if [ "$mode" != "sql" ] && ! residual_ok "$dst"; then
        rm -f "$dst"; note "left out (still held an account value after cleaning): $rel"; return 1
    fi
    return 0
}

# Read-only open of a database that the app may have open. With both -wal and -shm next to it, SQLite reads
# the WAL through -readonly (consistent; like any reader it leaves its read mark in the -shm index, while the
# database and the -wal stay untouched). Without a -wal, immutable=1, so SQLite creates no -wal / -shm file.
# A -wal with no -shm (no app has it open): the database and its -wal are copied to the temp folder and read
# there, so no -shm appears next to the original.
db_open_arg() {
    if [ -e "$1-wal" ]; then printf '%s' "$1"; else printf 'file:%s?immutable=1' "$1"; fi
}
sqlro() {   # sqlro DB SQL...
    local db="$1"; shift
    "$SQL" -readonly -batch -init /dev/null "$(db_open_arg "$db")" "$@"
}
errtail() { tail -3 "$WORK/err.txt" 2>/dev/null | tr '\n' ' ' | cut -c1-300; }

# Copy only the named tables of a database: read-only .dump, cleaned one SQL string at a time, loaded into a
# scratch database (all or nothing), checked there as decoded rows, then loaded into the copy; source and
# copied row counts go to the receipt. Names the database lacks are skipped.
copy_tables() {   # copy_tables SRC DST table...
    local src="$1" dst="$2" t have n=0 src_n dst_n rel="${1#$APP/}" rd tdb; shift 2
    [ -f "$src" ] || { note "skip (not found): $rel"; return 0; }
    mkdir -p "$(dirname "$dst")"
    rd="$src"
    if [ -e "$src-wal" ] && [ ! -e "$src-shm" ]; then
        rd="$WORK/dbcopy/$(printf '%s' "$rel" | tr '/' '_')"
        mkdir -p "$WORK/dbcopy"
        if ! { cp -p "$src" "$rd" && cp -p "$src-wal" "$rd-wal"; } 2>>"$WORK/err.txt"; then
            note "FAILED to read $rel: $(errtail)"; return 0
        fi
    fi
    have="$(sqlro "$rd" "SELECT name FROM sqlite_master WHERE type='table';" 2>>"$WORK/err.txt")" || {
        note "FAILED to read $rel: $(errtail)"; return 0; }
    tdb="$WORK/t.db"
    for t in "$@"; do
        printf '%s\n' "$have" | grep -qx "$t" || continue
        if ! sqlro "$rd" ".dump '$t'" > "$WORK/t.sql" 2>>"$WORK/err.txt"; then
            note "FAILED table $t of $rel: $(errtail)"; continue
        fi
        take "$WORK/t.sql" "$WORK/t.clean.sql" sql "table $t of $rel" || continue
        rm -f "$tdb"
        if ! "$SQL" -bail -batch -init /dev/null "$tdb" < "$WORK/t.clean.sql" 2>>"$WORK/err.txt"; then
            note "FAILED to load table $t of $rel (left out): $(errtail)"; continue
        fi
        "$SQL" -batch -init /dev/null "$tdb" "SELECT * FROM \"$t\";" > "$WORK/t.rows" 2>>"$WORK/err.txt"
        if ! residual_ok "$WORK/t.rows"; then
            note "left out (still held an account value after cleaning): table $t of $rel"; continue
        fi
        if ! "$SQL" -bail -batch -init /dev/null "$dst" < "$WORK/t.clean.sql" 2>>"$WORK/err.txt"; then
            note "FAILED to load table $t of $rel (left out): $(errtail)"
            "$SQL" -batch -init /dev/null "$dst" "DROP TABLE IF EXISTS \"$t\";" 2>/dev/null; continue
        fi
        src_n="$(sqlro "$rd" "SELECT count(*) FROM \"$t\";" 2>/dev/null)"
        dst_n="$("$SQL" -batch -init /dev/null "$dst" "SELECT count(*) FROM \"$t\";" 2>/dev/null)"
        printf '  %s %s: %s rows (source %s)\n' "${dst#$ST/}" "$t" "$dst_n" "$src_n" >> "$ROWS"
        [ "$src_n" = "$dst_n" ] || note "row count differs for $t of $rel: source $src_n, copy $dst_n"
        n=$((n + 1))
    done
    rm -f "$WORK/t.sql" "$WORK/t.clean.sql" "$WORK/t.rows" "$tdb"
    [ "$rd" = "$src" ] || rm -f "$rd" "$rd-wal" "$rd-shm"
    say "  ✓ $rel: $n table(s)"
}

say ""
say "1/6 Trading databases"
APPDB=""
for c in "$APP/data/app.db" "$APP/app.db"; do
    if [ -s "$c" ]; then APPDB="$c"; break; fi
done
if [ -n "$APPDB" ]; then
    # trade tables only (never a settings, session, sizer, margin or notification table)
    copy_tables "$APPDB" "$ST/db/app.db" \
        trades paper_trades vet_trades tma2_trades tma_trades tsg_trades tsg_v2_trades ha_trades \
        scalp_v3_trades scalpv5_trades scalp_v4_trades scalp_v2_groups trades_v2 trades_v3 \
        pst_hedge_trades pst_sell_trades tvx_trades shadow_links live_sizer_ledger lvb_conditions schema_migrations
else
    note "skip: no app.db found"
fi
copy_tables "$APP/slippage/slippage.db" "$ST/db/slippage.db" order_stamps
copy_tables "$APP/recon/recon.db" "$ST/db/recon.db" recon_runs recon_issues recon_value_issues recon_ignores
# The recorder: its config and status tables only, never the 1-minute bars.
REC="$APP/backtest/recorder/NIFTY.db"
[ -f "$REC" ] || REC="$APP/recorder/NIFTY.db"
copy_tables "$REC" "$ST/db/recorder_meta.db" \
    session_config config_changes day_status parity_results meta special_sessions band capture_import_days

say ""
say "2/6 Settings the strategies ran with"
k=0
for f in "$APP"/strategies/*.json "$APP"/strategies/*.json.bak-*; do
    [ -f "$f" ] || continue
    take "$f" "$ST/strategies/$(basename "$f")" data && k=$((k + 1))
done
for f in strategy_config.json global_config.json VERSION; do
    [ -f "$APP/$f" ] && take "$APP/$f" "$ST/$f" data && k=$((k + 1))
done
say "  ✓ $k file(s): strategies/, strategy_config.json, global_config.json, VERSION"

say ""
say "3/6 State: the app's own order ids per day, kill blocks, exit intents, carries"
k=0
if [ -d "$APP/state" ]; then
    for f in "$APP"/state/app_orders_*.txt; do
        [ -f "$f" ] || continue
        b="$(basename "$f" .txt)"; d="${b#app_orders_}"
        case "$d" in [0-9][0-9][0-9][0-9][0-9][0-9][0-9][0-9]) ;; *) continue ;; esac
        in_range "${d:0:4}-${d:4:2}-${d:6:2}" || continue
        take "$f" "$ST/state/$(basename "$f")" data && k=$((k + 1))
    done
    for f in "$APP"/state/vet_kill_block.json "$APP"/state/*_gtt_kill.json "$APP"/state/*_exit_intent.json \
             "$APP"/state/*_carry.json "$APP"/state/*_day_latch.json "$APP"/state/TSG_*_session.json; do
        [ -f "$f" ] || continue
        take "$f" "$ST/state/$(basename "$f")" data && k=$((k + 1))
    done
fi
say "  ✓ state: $k file(s)"

say ""
say "4/6 Captures and intents ($FROM to $TO)"
for d in vet_capture tma2_capture; do
    [ -d "$APP/$d" ] || continue
    k=0
    for f in "$APP/$d"/*; do
        [ -f "$f" ] || continue
        b="$(basename "$f")"
        day="$(printf '%s' "$b" | grep -oE '20[0-9]{2}-[0-9]{2}-[0-9]{2}' | head -1)"
        [ -n "$day" ] && in_range "$day" || continue
        take "$f" "$ST/$d/$b" data && k=$((k + 1))
    done
    say "  ✓ $d: $k file(s)"
done
if [ -d "$APP/trade_intents" ]; then
    k=0
    for f in "$APP"/trade_intents/*.json "$APP"/trade_intents/*.jsonl; do
        [ -f "$f" ] || continue
        take "$f" "$ST/trade_intents/$(basename "$f")" data && k=$((k + 1))
    done
    say "  ✓ trade_intents: $k file(s)"
fi

say ""
say "5/6 Day logs ($FROM to $TO), token-shaped and account values hidden"
k=0
if [ -z "$PERL" ]; then
    note "no perl on this Mac, so no logs were copied (nothing uncleaned leaves the Mac)"
else
    for f in "$APP"/logs/20??-??-??.log; do
        [ -f "$f" ] || continue
        day="$(basename "$f" .log)"
        in_range "$day" || continue
        take "$f" "$ST/logs/$day.log" log && k=$((k + 1))
    done
fi
say "  ✓ logs: $k day(s)"

app_version() {   # "version = 12.0.85" in VERSION (older builds: the bare number on line 1)
    local v
    v="$(grep -E '^[[:space:]]*version[[:space:]]*=' "$APP/VERSION" 2>/dev/null | head -1 | sed -E 's/^[^=]*=[[:space:]]*//')"
    [ -n "$v" ] || v="$(head -1 "$APP/VERSION" 2>/dev/null)"
    printf '%s' "${v:-?}"
}
# sha256 of a file: shasum (itself a perl script) when it runs, else openssl (LibreSSL ships with macOS)
sha256_of() {
    local h
    h="$(shasum -a 256 "$1" 2>/dev/null | cut -c1-64)"
    case "$h" in *[!0-9a-f]*|"") h="" ;; esac
    [ "${#h}" -eq 64 ] || h="$(openssl dgst -sha256 -r "$1" 2>/dev/null | cut -c1-64)"
    case "$h" in *[!0-9a-f]*|"") return 1 ;; esac
    [ "${#h}" -eq 64 ] || return 1
    printf '%s' "$h"
}

say ""
say "6/6 Receipt, checksums, archive"
{
    printf 'Scalp Terminal trading-records export\nkit: %s\nmade: %s\nmac: %s (macOS %s)\napp version: %s\nsqlite: %s\ndays: %s to %s\n\n' \
        "$KIT" "$(date '+%Y-%m-%d %H:%M:%S %z')" "$HOSTNAME_SAFE" "$(sw_vers -productVersion 2>/dev/null || echo ?)" \
        "$(app_version)" "$("$SQL" -version 2>/dev/null | cut -d' ' -f1-2)" "$FROM" "$TO"
    printf 'Rows per table:\n'
    if [ -s "$ROWS" ]; then cat "$ROWS"; else printf '  none\n'; fi
    printf '\nFiles: %s\n' "$(find "$ST" -type f | wc -l | tr -d ' ')"
    printf 'Account values hidden: %s kind(s)\n' "$NVALS"
    if [ -n "$CID_SRC" ]; then printf '  Kite client id: found (%s)\n' "$CID_SRC"
    else printf '  Kite client id: NOT FOUND, so every word shaped like one was hidden\n'; fi
    if [ -n "$(grab "$APP/zerodha/profile.json" 'user_name' | tidy)$NAME_LOGS" ]; then printf '  account name: found\n'
    else printf '  account name: not found\n'; fi
    printf '  Telegram chat ids: %s\n' "${NCHAT:-0}"
    printf 'Hidden spots: %s\n' "$(find "$ST" -type f -print0 | xargs -0 cat 2>/dev/null | grep -a -o '<hidden>\|<licence>' | wc -l | tr -d ' ')"
    printf '\nNotes:\n'
    if [ -s "$NOTES" ]; then sed 's/^/  /' "$NOTES"; else printf '  none\n'; fi
    printf '\nNever copied: zerodha/ angelone/ license/ config/ relay_config.json telegram_config.json telegram_chat_history.json app_settings.json setup_state.json backend.log state/ session files, database backups, market-data bars.\n'
} > "$RECEIPT"
(cd "$ST" && find . -type f ! -name MANIFEST.sha256 | sort | while IFS= read -r f; do
    h="$(sha256_of "$f")" || exit 1
    printf '%s  %s\n' "$h" "$f"
done > MANIFEST.sha256) || fail "Could not write the checksums."

ARC=""
for o in "$OUT" "$HOME/scalp-rescue"; do
    mkdir -p "$o" 2>/dev/null || continue
    # COPYFILE_DISABLE: no macOS "._" metadata files inside the archive
    if COPYFILE_DISABLE=1 tar -czf "$o/$NAME.tar.gz.part" -C "$WORK" "$NAME" 2>>"$WORK/err.txt" \
        && mv "$o/$NAME.tar.gz.part" "$o/$NAME.tar.gz"; then
        ARC="$o/$NAME.tar.gz"; break
    fi
    rm -f "$o/$NAME.tar.gz.part"
done
[ -n "$ARC" ] || fail "Could not write the archive to $OUT or ~/scalp-rescue."
AH="$(sha256_of "$ARC")" || fail "Could not write the archive checksum."
printf '%s  %s\n' "$AH" "$NAME.tar.gz" > "$ARC.sha256" || fail "Could not write the archive checksum."

say ""
say "✓ Done. Send these two files to Anbu:"
say "    $ARC  ($(du -h "$ARC" | cut -f1))"
say "    $ARC.sha256"
say "  Nothing in $APP was changed."
if [ "${SCALP_RESCUE_NO_OPEN:-0}" != "1" ]; then
    open -R "$ARC" 2>/dev/null || true
fi
pause_end
exit 0
