#!/bin/sh
# Build the four parsers and check that they agree.
#
#   rd     mjavac's own recursive descent          (rd_dump.c + ../javac/mjavac.c)
#   ll1    LL(1) table and a stack                 (ll1.py)
#   lalr   LALR(1) table built in this directory   (lr.py)
#   bison  LALR(1) tables built by bison, lexer by flex   (stmt.y, stmt.l)
#
#   sh run.sh [count]      count = number of random statements, default 3000
set -e
cd "$(dirname "$0")"
B=../build/parselab
N=${1:-3000}
mkdir -p $B

echo "== build"
cc -w -O2 -o $B/rd rd_dump.c
bison -d -o $B/stmt.tab.c stmt.y
flex -o $B/lex.yy.c stmt.l
cc -w -O2 -I$B -o $B/bison $B/stmt.tab.c $B/lex.yy.c
echo "rd and bison built in $B"

echo
echo "== LL(1) tables"
python3 ll1.py

echo
echo "== LR tables"
python3 lr.py

echo "== the same grammars through bison"
for g in G0 G1; do
  python3 lr.py -y $g > $B/$g.y
  printf '%s: ' $g
  bison -v -o $B/$g.tab.c $B/$g.y 2>&1 | sed 's/.*: //' | tr '\n' ' '
  echo "$(grep -c '^state [0-9]' $B/$g.output) states"
done

echo
echo "== the tables bison and flex generated for stmt.y and stmt.l"
for t in yytranslate yypact yydefact yytable yycheck yypgoto yydefgoto yyr1 yyr2; do
  printf '  %-12s %5s entries\n' $t "$(awk "/ $t\\[\\] =/{f=1;next} f&&/};/{exit} f" $B/stmt.tab.c | tr -cd ',' | wc -c | awk '{print $1+1}')"
done
for t in yy_ec yy_accept yy_base yy_def yy_nxt yy_chk; do
  printf '  %-12s %5s entries\n' $t "$(awk "/ $t\\[[0-9]*\\] =/{f=1;next} f&&/} ;/{exit} f" $B/lex.yy.c | tr -cd ',' | wc -c | awk '{print $1+1}')"
done

echo
echo "== same trees?"
python3 gen_tests.py $N 1 > $B/random.txt
for t in tests.txt $B/random.txt; do
  $B/rd $t > $B/out.rd
  python3 ll1.py $t > $B/out.ll1
  python3 lr.py $t > $B/out.lalr
  $B/bison $t > $B/out.bison
  n=$(wc -l < $B/out.rd | tr -d ' ')
  for p in ll1 lalr bison; do
    if cmp -s $B/out.rd $B/out.$p; then
      echo "  $(basename $t): $p = rd on all $n statements"
    else
      echo "  $(basename $t): $p DIFFERS from rd"; diff $B/out.rd $B/out.$p | head -4; exit 1
    fi
  done
done

echo
echo "== wrong input must be refused by all four"
bad=0
while IFS= read -r line; do
  printf '%s\n' "$line" > $B/bad1.txt
  for p in "$B/rd" "python3 ll1.py" "python3 lr.py" "$B/bison"; do
    if $p $B/bad1.txt > /dev/null 2>&1; then
      echo "  ACCEPTED by $p: $line"; bad=1
    fi
  done
done < bad.txt
[ $bad = 0 ] && echo "  all $(wc -l < bad.txt | tr -d ' ') lines of bad.txt refused by all four"
exit $bad
