#!/usr/bin/env bash
set -euo pipefail

LANGUAGES_TOML="${1:-/opt/reejudge/languages.toml}"
PCH_OUT_DIR="${2:-/opt/reejudge/pch}"

if [ ! -f "$LANGUAGES_TOML" ]; then
    echo "ERROR: languages.toml not found at $LANGUAGES_TOML" >&2
    exit 1
fi

read -r COMPILER PCH_HEADER PCH_FLAGS_STR < <(
    python3 - "$LANGUAGES_TOML" <<'PY'
import sys, tomllib
with open(sys.argv[1], "rb") as f:
    cfg = tomllib.load(f)["languages"]["CPP20"]
print(cfg["compiler"], cfg["pch_header"], " ".join(cfg["pch_flags"]))
PY
)

read -r -a PCH_FLAGS <<< "$PCH_FLAGS_STR"

HEADER_PATH="$(
    python3 - "$COMPILER" "$PCH_HEADER" "${PCH_FLAGS[@]}" <<'PY'
import re
import subprocess
import sys

compiler, header, *flags = sys.argv[1:]
proc = subprocess.run(
    [compiler, "-E", "-x", "c++", "-", *flags],
    input=f"#include <{header}>\n",
    text=True,
    capture_output=True,
    check=True,
)
pattern = re.compile(r'"(/[^"]*' + re.escape(header) + r')"')
match = pattern.search(proc.stdout)
if not match:
    sys.exit(1)
print(match.group(1))
PY
)"

if [ -z "$HEADER_PATH" ] || [ ! -f "$HEADER_PATH" ]; then
    echo "ERROR: could not locate system header <$PCH_HEADER>" >&2
    exit 1
fi

GCH_PATH="$PCH_OUT_DIR/${PCH_HEADER}.gch"
mkdir -p "$(dirname "$GCH_PATH")"

echo "Building C++20 PCH: $HEADER_PATH -> $GCH_PATH"
echo "Flags (from languages.toml): ${PCH_FLAGS[*]}"
"$COMPILER" -x c++-header "${PCH_FLAGS[@]}" "$HEADER_PATH" -o "$GCH_PATH"

chmod 0755 "$PCH_OUT_DIR" "$(dirname "$GCH_PATH")"
chmod 0644 "$GCH_PATH"

PROBE_CPP="$(mktemp /tmp/pch-probe-XXXXXX.cpp)"
trap 'rm -f "$PROBE_CPP"' EXIT
printf '#include <%s>\nint main() { return 0; }\n' "$PCH_HEADER" > "$PROBE_CPP"

H_OUTPUT="$("$COMPILER" -H -I"$PCH_OUT_DIR" "${PCH_FLAGS[@]}" -fsyntax-only "$PROBE_CPP" 2>&1)"
if ! printf '%s\n' "$H_OUTPUT" | grep -Fq "! $GCH_PATH"; then
    echo "ERROR: PCH hit verification failed! Expected '! $GCH_PATH' in g++ -H output:" >&2
    printf '%s\n' "$H_OUTPUT" >&2
    exit 1
fi

echo "Verified PCH hit: ! $GCH_PATH"
