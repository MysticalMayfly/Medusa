#!/bin/zsh
# Medusa launcher. Double-click to start; close this window to stop.
# Uses Homebrew's newest Python only (never Apple's /usr/bin/python3).

PORT=4321
APP_DIR="${0:A:h}"
cd "$APP_DIR" || exit 1

say() { print -P "%F{245}›%f $1"; }
fail() {
  print -P "\n%F{203}✗ $1%f"
  [[ -n "$2" ]] && print "  $2"
  print "\nPress any key to close this window."
  read -k 1
  exit 1
}

print -P "%B%F{255}Medusa%f%b"

# 1. Homebrew (Apple Silicon first, then Intel)
BREW=""
for b in /opt/homebrew/bin/brew /usr/local/bin/brew; do
  [[ -x "$b" ]] && { BREW="$b"; break; }
done
[[ -z "$BREW" ]] && fail "Homebrew is not installed." "Install it from https://brew.sh, then double-click this file again."
BREW_PREFIX="$("$BREW" --prefix)"

# 2. brew update no longer runs here: it took 3 to 20+ seconds (more on a slow network) before Medusa could even start.
#    It now runs after Medusa is open, in the background, at most once a day (see the end of this file).

# 3. Newest Homebrew Python (python3.X in Homebrew's bin, highest version wins)
pick_python() {
  local best="" bestv=0 p v
  for p in "$BREW_PREFIX"/bin/python3.<->(N); do
    v="${p:t}"; v="${v#python3.}"
    (( v > bestv )) && { bestv=$v; best="$p"; }
  done
  print -r -- "$best"
}
PY="$(pick_python)"
if [[ -z "$PY" ]]; then
  say "No Homebrew Python found. Installing it (first run only)…"
  "$BREW" install python || fail "Could not install Python with Homebrew."
  PY="$(pick_python)"
  [[ -z "$PY" ]] && fail "Python still not found after installing."
fi
case "$PY" in /usr/bin/*|/System/*) fail "Refusing to use Apple's Python ($PY)." ;; esac
PYV="$("$PY" -c 'import sys; print("%d.%d" % sys.version_info[:2])')"
"$PY" -c 'import sys; sys.exit(0 if sys.version_info >= (3, 10) else 1)' || fail "Python $PYV is too old." "Run: brew install python"
"$PY" -c 'import sqlite3, ssl' 2>/dev/null || fail "This Python is missing sqlite3 or ssl." "Run: brew reinstall python@$PYV"
say "Using Homebrew Python $PYV ($PY)"

# 4. Folders and the keys file
mkdir -p data/backups config
if [[ ! -f config/keys.env ]]; then
  printf '# Medusa API keys\nTMDB_READ_TOKEN=\nTRAKT_CLIENT_ID=\n' > config/keys.env
  chmod 600 config/keys.env
fi

# 5. Port check (Trakt sign-in is registered for exactly this port)
if /usr/sbin/lsof -nP -iTCP:$PORT -sTCP:LISTEN >/dev/null 2>&1; then
  if /usr/bin/curl -s --max-time 2 "http://localhost:$PORT/api/health" | grep -q '"ok"'; then
    say "Medusa is already running. Opening it."
    open "http://localhost:$PORT"
    exit 0
  fi
  fail "Port $PORT is used by another program." "Close that program, then double-click this file again."
fi

# 6. Start the server; stop it when this window closes
SERVER_PID=""
cleanup() {
  if [[ -n "$SERVER_PID" ]] && kill -0 "$SERVER_PID" 2>/dev/null; then
    kill "$SERVER_PID" 2>/dev/null
    for i in {1..20}; do kill -0 "$SERVER_PID" 2>/dev/null || break; sleep 0.1; done
    kill -9 "$SERVER_PID" 2>/dev/null
  fi
}
trap cleanup EXIT
trap 'cleanup; exit 0' HUP INT TERM

"$PY" -E -s -u -m app.server --port $PORT --parent-pid $$ &
SERVER_PID=$!

for i in {1..100}; do
  /usr/bin/curl -s --max-time 1 "http://localhost:$PORT/api/health" | grep -q '"ok"' && break
  kill -0 "$SERVER_PID" 2>/dev/null || fail "The server stopped while starting. See the messages above."
  sleep 0.2
done
open "http://localhost:$PORT"
print -P "\n%F{114}●%f Open at %Bhttp://localhost:$PORT%b. Keep this window open; close it to stop the app.\n"

# 7. Keep Homebrew's package list fresh without making anyone wait: in the background, once a day, only when online.
STAMP="data/.brew-updated"
if [[ ! -f "$STAMP" || -n "$(find "$STAMP" -mmin +1440 2>/dev/null)" ]]; then
  ( /usr/bin/curl -s --head --max-time 4 https://github.com >/dev/null 2>&1 && "$BREW" update --quiet >/dev/null 2>&1 && touch "$STAMP" ) &
fi
wait "$SERVER_PID"
