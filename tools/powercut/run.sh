#!/bin/sh
# Sector-level power-cut test of ext2, its journal and mygres, on the host.
#   tools/powercut/run.sh                 all combinations
#   tools/powercut/run.sh db none         one of them; VERBOSE=1 for kernel output
# JOBS = processes per combination (4), SECS = time for the sampled "err" runs
# (40), ERR=at,len,lands = only this injected error, cut at every write
# (as printed by a failure: "errors at write 2540 x1 (lost)" is 2540,1,0),
# OUT = work directory, KSRC = tree to take the kernel files from.
set -e
cd "$(dirname "$0")/../.."
here=tools/powercut
KSRC=${KSRC:-.}
OUT=${OUT:-tools/powercut/out}
CC=${HOSTCC:-cc}
E2=
for d in /opt/homebrew/opt/e2fsprogs/sbin /usr/local/opt/e2fsprogs/sbin /sbin /usr/sbin; do
  [ -x "$d/e2fsck" ] && [ -z "$E2" ] && E2=$d
done
[ -n "$E2" ] || { echo "e2fsprogs not found"; exit 2; }
mkdir -p "$OUT"

# The kernel sources are used as they are, except for the init-table entry.
K="-w -g -O1 -ffreestanding -fno-builtin -fno-stack-protector -I$KSRC/include -I$here -I$KSRC -I$KSRC/kernel
   -DFS_TRACE=0 -Dprintf=k_printf -Dmemset=k_memset -Dmemmove=k_memmove
   -Dstrlen=k_strlen -Dstrncmp=k_strncmp"
objs=
for f in ext2/ext2 ext2/xjournal bio; do
  b=$(basename $f)
  sed 's/^late_initcall_ord.*//' "$KSRC/kernel/fs/$f.c" > "$OUT/$b.c"
  $CC $K -c "$OUT/$b.c" -o "$OUT/$b.o"
  objs="$objs $OUT/$b.o"
done
$CC $K -c $here/kstubs.c -o "$OUT/kstubs.o"
. tools/mygres/engine.sh
engine "$OUT/engine.c" /db
# The simulated partition has 4 MiB, so the database is smaller here.
$CC -w -g -O1 -DHEAP_PAGES=32 -DE2FSCK="\"$E2/e2fsck\"" -I$here/shim -I$here -I"$OUT" -I. -idirafter "$KSRC/include" \
  $here/powercut.c user/ssh_crypto.c user/tweetnacl.c $objs "$OUT/kstubs.o" -o "$OUT/powercut"

rm -f "$OUT/base.img"
dd if=/dev/zero of="$OUT/base.img" bs=4096 count=1024 2>/dev/null
"$E2/mke2fs" -q -F -t ext2 -b 4096 \
  -O filetype,sparse_super,large_file,^has_journal,^extent,^64bit,^metadata_csum "$OUT/base.img"

one() {
  d="$OUT/$1-$2"; mkdir -p "$d"
  (cd "$d" && ../powercut "$1" "$2" ../base.img)
}
if [ $# -ge 2 ]; then one "$1" "$2"; exit; fi
rc=0
for w in fs db dbbig dbrow dbfull; do for f in none err rooterr; do one $w $f || rc=1; done; done
exit $rc
