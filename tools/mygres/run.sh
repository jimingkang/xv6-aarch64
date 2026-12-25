#!/bin/sh
# Isolation-level test of mygres on the development machine.
#   tools/mygres/run.sh
# The same checks against a running xv6 (keys 1-9 and 100-139 are overwritten):
#   tools/mygres/isolation.py HOST PORT
set -e
cd "$(dirname "$0")/../.."
OUT=${OUT:-tools/mygres/out}
mkdir -p "$OUT"
sed -e 's#"/var/lib/mygres#"./db#' -e 's#"/var/run/mygres.ipc#"./db/ipc#' user/mygres/main.c > "$OUT/engine.c"
${HOSTCC:-cc} -w -g -O1 -Itools/powercut/shim -Itools/powercut -I"$OUT" -idirafter include \
  tools/mygres/server.c -o "$OUT/server"
exec python3 tools/mygres/isolation.py --local "$OUT"
