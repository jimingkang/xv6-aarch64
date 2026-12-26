#!/bin/sh
# Test mygres on the development machine: isolation, locks, SQL, crashes, login;
# then the rules of Raft in a simulation, and three servers as a cluster.
#   tools/mygres/run.sh
#   CLUSTER_SECONDS=120 tools/mygres/run.sh    more random faults in the cluster
# The SQL part against a running xv6 with a fresh database (kv is overwritten):
#   tools/mygres/test.py HOST PORT
set -e
cd "$(dirname "$0")/../.."
OUT=${OUT:-tools/mygres/out}
mkdir -p "$OUT"
. tools/mygres/engine.sh
engine "$OUT/engine.c" ./db
S=tools/powercut/shim
# Elections after 0.3 s without a primary instead of 1 s, to keep the tests short.
${HOSTCC:-cc} -w -g -O1 -DCHECKPOINT_TIMEOUT=${CHECKPOINT_TIMEOUT:-2} \
  -DRAFT_ELECTION_US=300000 -I$S -Itools/powercut \
  -I"$OUT" -I. -idirafter include tools/mygres/server.c user/ssh_crypto.c user/tweetnacl.c -o "$OUT/server"
${HOSTCC:-cc} -O2 -Wall -I$S -I. tools/mygres/raftsim.c user/mygres/replication/raft.c \
  -o "$OUT/raftsim"
python3 tools/mygres/test.py --local "$OUT"
"$OUT/raftsim" 200 3
"$OUT/raftsim" 100 5
exec python3 tools/mygres/cluster.py "$OUT" ${CLUSTER_SECONDS:-20}
