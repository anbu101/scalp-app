#!/usr/bin/env bash
# ── BUILD_PINS_20270101 ── (TD-440, DEF-430) Does a packed backend really start? A build can pass every gate and still not start.
#   bash scripts/start_test.sh LAUNCHER [SECONDS]
# Starts it once with an empty home folder and nothing of this shell's settings (SCALP_APP_HOME, DB_PATH and the like would lead it to the
# real data), on port 47399, with a dead address for the licence server and the Fleet Monitor; waits for /health; stops it by its process
# id. Exit 0: it answered. Exit 1: it stopped, or did not answer in time; the end of its log is shown.
set -u
LAUNCHER="${1:?usage: start_test.sh LAUNCHER [SECONDS]}"
LIMIT="${2:-180}"
PORT="${START_TEST_PORT:-47399}"
URL="http://127.0.0.1:$PORT/health"

[ -x "$LAUNCHER" ] || { echo "start test: $LAUNCHER is not there or cannot be run"; exit 1; }
LAUNCHER="$(cd "$(dirname "$LAUNCHER")" && pwd)/$(basename "$LAUNCHER")"
# an answer of somebody else on this port would count as a pass
if (exec 3<>"/dev/tcp/127.0.0.1/$PORT") 2>/dev/null; then echo "start test: port $PORT is in use, stop what listens there first"; exit 1; fi

T="$(mktemp -d "${TMPDIR:-/tmp}/scalp_start_test_XXXXXX")"
PID=""
stop() {
  if [ -n "$PID" ] && kill -0 "$PID" 2>/dev/null; then
    kill "$PID" 2>/dev/null
    for _ in $(seq 1 20); do kill -0 "$PID" 2>/dev/null || break; sleep 0.5; done
    kill -9 "$PID" 2>/dev/null
  fi
  [ -n "$PID" ] && wait "$PID" 2>/dev/null
  rm -rf "$T"
}
trap stop EXIT
trap 'exit 1' INT TERM

mkdir "$T/home" "$T/tmp"
cd "$T/home" || exit 1
env -i HOME="$T/home" TMPDIR="$T/tmp" PATH="/usr/bin:/bin:/usr/sbin:/sbin" LANG="en_US.UTF-8" \
  SCALP_HOST=127.0.0.1 SCALP_PORT="$PORT" SCALP_LICENSE_SERVER=http://127.0.0.1:9 SCALP_MONITOR_URL=http://127.0.0.1:9 \
  "$LAUNCHER" > "$T/start.log" 2>&1 &
PID=$!

T0=$SECONDS
WHY="no answer on $URL within $LIMIT seconds"
while [ $((SECONDS - T0)) -lt "$LIMIT" ]; do
  if ! kill -0 "$PID" 2>/dev/null; then WHY="it stopped by itself after $((SECONDS - T0)) seconds"; break; fi
  if curl -fs -m 5 "$URL" > "$T/health" 2>/dev/null && kill -0 "$PID" 2>/dev/null; then
    echo "start test: the packed backend answers after $((SECONDS - T0)) seconds: $(cat "$T/health")"
    exit 0
  fi
  sleep 1
done
echo "start test: THE PACKED BACKEND DOES NOT START: $WHY. The end of its log:"
tail -40 "$T/start.log"
exit 1
