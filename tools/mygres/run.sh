#!/bin/sh
# Test mygres on the development machine: isolation, locks, SQL, crashes, login.
#   tools/mygres/run.sh
# The SQL part against a running xv6 with a fresh database (kv is overwritten):
#   tools/mygres/test.py HOST PORT
set -e
cd "$(dirname "$0")/../.."
OUT=${OUT:-tools/mygres/out}
mkdir -p "$OUT"
. tools/mygres/engine.sh
engine "$OUT/engine.c" ./db
S=tools/powercut/shim
${HOSTCC:-cc} -w -g -O1 -DCHECKPOINT_TIMEOUT=${CHECKPOINT_TIMEOUT:-2} -I$S -Itools/powercut \
  -I"$OUT" -I. -idirafter include tools/mygres/server.c user/ssh_crypto.c user/tweetnacl.c -o "$OUT/server"
exec python3 tools/mygres/test.py --local "$OUT"
