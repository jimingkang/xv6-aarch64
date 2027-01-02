#!/bin/sh
# 编译每一步，运行一遍，并核对各步之间应该相同的输出。
#
#   sh check.sh
#
# 编译出来的程序放在 /tmp/mygres-course，不放在源码目录里。
set -e
cd "$(dirname "$0")"
OUT=${OUT:-/tmp/mygres-course}
CC="${CC:-cc} -Wall -Wextra -Werror"
mkdir -p $OUT
fail=0
SQL="UPDATE users SET age = age + 1 WHERE id = 1"

$CC -o $OUT/lexer 01-lexer/main.c 01-lexer/lexer.c
$CC -o $OUT/rules 02-rules/parser.c 02-rules/lexer.c
$CC -o $OUT/loops 03-loops/parser.c 03-loops/lexer.c
(cd 04-tree && $CC -o $OUT/tree parser.c tokens.c tree.c lexer.c)
(cd 05-operators && $CC -o $OUT/layered main.c layered.c tokens.c tree.c lexer.c &&
                    $CC -o $OUT/climbing main.c climbing.c tokens.c tree.c lexer.c)
(cd 06-statements && $CC -o $OUT/sql parser.c tokens.c tree.c lexer.c)
$CC -o $OUT/table 07-table/table.c 07-table/lexer.c
bison -o $OUT/sql.tab.c 08-bison/sql.y
(cd 09-names && $CC -o $OUT/names main.c analyze.c catalog.c parser.c tokens.c tree.c lexer.c)
(cd 10-types && $CC -o $OUT/types main.c analyze.c catalog.c parser.c tokens.c tree.c lexer.c)
(cd 11-groupby && $CC -o $OUT/groupby main.c analyze.c catalog.c parser.c tokens.c tree.c lexer.c)
BACK="ops.c data.c analyze.c catalog.c parser.c tokens.c tree.c lexer.c"
(cd 12-code && $CC -o $OUT/code main.c codegen.c vm.c eval.c $BACK)
(cd 13-jumps && $CC -o $OUT/jumps main.c codegen.c vm.c eval.c $BACK)
(cd 14-plan && $CC -o $OUT/plan main.c plan.c codegen.c vm.c $BACK)
${CC% -Wall*} -I08-bison -o $OUT/sql-bison $OUT/sql.tab.c 08-bison/tree.c 08-bison/lexer.c

# 后一步原样复制前一步的文件：复制来的必须一字不差。
same() {
  cmp -s "$1" "$2" || { echo "不同：$1 $2"; fail=1; }
}
for d in 02-rules 03-loops 04-tree 05-operators 06-statements 07-table 08-bison \
         09-names 10-types 11-groupby 12-code 13-jumps 14-plan; do
  same 01-lexer/lexer.h $d/lexer.h
  same 01-lexer/lexer.c $d/lexer.c
done
same 06-statements/tree.h 08-bison/tree.h
same 06-statements/tree.c 08-bison/tree.c
for f in tokens.h tokens.c; do
  same 06-statements/$f 09-names/$f
done
for f in tokens.h tokens.c parser.h parser.c catalog.h catalog.c analyze.h; do
  same 09-names/$f 10-types/$f
done
for f in tokens.h parser.h catalog.h catalog.c analyze.h; do
  same 10-types/$f 11-groupby/$f
done
# 第 12 步起是后端：前端的文件原样带着，第 14 步只公开了 analyze.c 的两个函数。
for f in tokens.h tokens.c tree.h tree.c parser.h parser.c catalog.h catalog.c; do
  same 11-groupby/$f 12-code/$f
  same 11-groupby/$f 14-plan/$f
done
same 11-groupby/analyze.h 12-code/analyze.h
same 11-groupby/analyze.c 12-code/analyze.c
for f in analyze.h analyze.c tokens.c tree.c parser.c catalog.c value.h data.c eval.c; do
  same 12-code/$f 13-jumps/$f
done
same 13-jumps/data.c 14-plan/data.c

echo "== 01 词法"
$OUT/lexer "$SQL" | tr '\n' ' '; echo
echo "== 02 一条规则一个函数 / 03 改成循环 / 07 分析表：同样的语句，同样的结论"
while IFS= read -r s; do
  a=0; $OUT/rules "$s" > /dev/null || a=1
  b=0; $OUT/loops "$s" > /dev/null || b=1
  c=0; $OUT/table "$s" > /dev/null || c=1
  if [ $a$b != $c$c ]; then echo "结论不同（$a $b $c）：$s"; fail=1; fi
  echo "  $( [ $a = 0 ] && echo 合法 || echo 非法 )  $s"
done <<'END'
UPDATE users SET age = age + 1 WHERE id = 1
UPDATE users SET age = (age + 1) * 2 / 3 - 4, ok = 'y'
UPDATE "update" SET "set" = 1 WHERE (a) = b
UPDATE users SET age = 1 FROM t
UPDATE users SET age = 1 +
UPDATE users SET age = 1,
UPDATE users SET age = (1
UPDATE users SET = 1
UPDATE users age = 1
UPDATE users SET a = 1 WHERE a
END
echo "== 04 语法树"
$OUT/tree "UPDATE users SET age = age + 1 * 2 - 3 WHERE id = 1"
echo "== 05 两种表达式写法"
while IFS= read -r s; do
  $OUT/layered "$s" > $OUT/a.txt || true
  $OUT/climbing "$s" > $OUT/b.txt || true
  cmp -s $OUT/a.txt $OUT/b.txt || { echo "不同：$s"; fail=1; }
done <<'END'
UPDATE t SET a = 1 + 2 * 3 - 4 WHERE NOT a = 1 OR b < 2 AND c > -3
UPDATE t SET a = - - 1 * -b % 2, s = 'x' || 'y' || z WHERE NOT NOT a <> b AND (c OR d) = e >= f
UPDATE t SET a = -(1 + 2) * 3 WHERE a = b = c OR NOT d AND e
UPDATE t SET a = 1 + NOT b
UPDATE t SET a = 1 AND
END
$OUT/climbing "UPDATE t SET a = 1 + 2 * 3 WHERE NOT a = 1 OR b < 2 AND c > -3"
echo "== 06 手写 / 08 Bison：tests.sql 的输出"
$OUT/sql < tests.sql > $OUT/hand.txt
$OUT/sql-bison < tests.sql > $OUT/bison.txt
if cmp -s $OUT/hand.txt $OUT/bison.txt; then
  echo "  相同，$(wc -l < $OUT/hand.txt | tr -d ' ') 行"
else
  echo "  不同"; fail=1
fi
echo "== 06 手写 / 08 Bison：errors.txt 里的每一句都必须被拒绝"
while IFS= read -r s; do
  a=0; $OUT/sql "$s" > $OUT/a.txt || a=1
  b=0; $OUT/sql-bison "$s" > $OUT/b.txt || b=1
  if [ $a$b != 11 ]; then echo "没有拒绝（$a $b）：$s"; fail=1; fi
  if grep -q "^[A-Z]" $OUT/a.txt $OUT/b.txt; then echo "出错前打印了语句：$s"; fail=1; fi
done < errors.txt
echo "  $(grep -c . errors.txt) 句"
echo "== 09 名字 / 10 类型：语义分析不改变树的形状"
# 去掉列的编号，第 9 步的输出就是第 6 步的；再去掉类型，第 10 步的就是第 9 步的。
$OUT/sql < analyze.sql > $OUT/a.txt
$OUT/names < analyze.sql > $OUT/b.txt
$OUT/types < analyze.sql > $OUT/c.txt
if sed 's/#[0-9]*//g' $OUT/b.txt | cmp -s - $OUT/a.txt &&
   sed 's/ : [a-z]*$//' $OUT/c.txt | cmp -s - $OUT/b.txt; then
  echo "  相同，$(wc -l < $OUT/a.txt | tr -d ' ') 行"
else
  echo "  不同"; fail=1
fi
$OUT/types "SELECT name, age + 1 next FROM users WHERE id = '5'"
echo "== 错误在哪一步发现：stages.txt 每行开头是应该发现它的那一步"
# 06 只有词法和语法；09 加上名字；10 加上类型。早一步的程序发现不了晚一步的错。
# 11 只多认识一个子句，对这些语句的结论必须和 10 相同。
stage() {
  case "$($1 "$2" 2>&1 | grep 错误 | head -1)" in
    词法错误*) echo 词法 ;; 语法错误*|错误*) echo 语法 ;;
    语义错误*) echo 语义 ;; *) echo 无 ;;
  esac
}
while IFS='|' read -r want s; do
  a=$(stage $OUT/sql "$s"); b=$(stage $OUT/names "$s"); c=$(stage $OUT/types "$s")
  case $want in
    词法|语法) ok=$([ $a$b$c = $want$want$want ] && echo 1 || echo 0) ;;
    名字) ok=$([ $a$b$c = 无语义语义 ] && echo 1 || echo 0) ;;
    类型) ok=$([ $a$b$c = 无无语义 ] && echo 1 || echo 0) ;;
    执行) ok=$([ $a$b$c = 无无无 ] && echo 1 || echo 0) ;;
  esac
  if [ $ok = 0 ]; then echo "不对（$want：$a $b $c）：$s"; fail=1; fi
  if [ "$(stage $OUT/groupby "$s")" != $c ]; then echo "11 和 10 不同：$s"; fail=1; fi
  printf "  %s  %-44s %s\n" "$want" "$s" "$($OUT/types "$s" 2>&1 | grep 错误 | head -1)"
done < stages.txt
echo "== 11 GROUP BY：没有 GROUP BY 的语句，输出和第 10 步相同"
$OUT/groupby < analyze.sql > $OUT/d.txt
if cmp -s $OUT/c.txt $OUT/d.txt; then
  echo "  相同，$(wc -l < $OUT/d.txt | tr -d ' ') 行"
else
  echo "  不同"; fail=1
fi
$OUT/groupby "SELECT age + 1, max(name) FROM users GROUP BY age + 1 ORDER BY age + 1"
echo "== 11 GROUP BY：groupby.txt 每行开头是它应该得到的结论"
# 第 10 步不认识 GROUP BY，这里的每一句在它那里都是语法错误。
while IFS='|' read -r want s; do
  if [ "$(stage $OUT/types "$s")" != 语法 ]; then echo "第 10 步没有拒绝：$s"; fail=1; fi
  got=$(stage $OUT/groupby "$s")
  case $want in
    合法) ok=$([ $got = 无 ] && echo 1 || echo 0) ;;
    语法) ok=$([ $got = 语法 ] && echo 1 || echo 0) ;;
    *)    ok=$([ $got = 语义 ] && echo 1 || echo 0) ;;
  esac
  if [ $ok = 0 ]; then echo "不对（$want：$got）：$s"; fail=1; fi
  printf "  %s  %-58s %s\n" "$want" "$s" "$($OUT/groupby "$s" 2>&1 | grep 错误 | head -1)"
done < groupby.txt
echo "== 12 指令 / 13 跳转：执行指令和在树上求值，run.sql 的结果"
HAZARD="SELECT id FROM users WHERE id <> 1 AND 10 / (id - 1) > 2"
$OUT/code -tree < run.sql > $OUT/tree.txt
for p in code jumps; do
  $OUT/$p -run < run.sql | cmp -s - $OUT/tree.txt || { echo "  $p -run 不同"; fail=1; }
  $OUT/$p -tree < run.sql | cmp -s - $OUT/tree.txt || { echo "  $p -tree 不同"; fail=1; }
done
echo "  相同，$(wc -l < $OUT/tree.txt | tr -d ' ') 行"
$OUT/jumps "SELECT name FROM users WHERE age IS NULL OR age > 26 AND ok"
# 第 12 步两边都算，所以这一句它执行出错；在树上求值和第 13 步都不会。
echo "  $HAZARD"
a=$($OUT/code -run "$HAZARD" | tr '\n' ' ') || true
b=$($OUT/jumps -run "$HAZARD" | tr '\n' ' ')
c=$($OUT/jumps -tree "$HAZARD" | tr '\n' ' ')
echo "    12 指令：$a"; echo "    13 指令：$b"; echo "    在树上：$c"
case "$a" in *除以零*) ;; *) echo "第 12 步应该除以零"; fail=1 ;; esac
if [ "$b" != "2 3 4 " ] || [ "$b" != "$c" ]; then echo "第 13 步不对"; fail=1; fi
echo "== 14 计划树"
$OUT/plan -run < run.sql | cmp -s - $OUT/tree.txt || { echo "  run.sql 的结果和第 13 步不同"; fail=1; }
$OUT/plan "SELECT age, count(*), max(name) FROM users WHERE age IS NOT NULL GROUP BY age ORDER BY count(*) DESC, age LIMIT 2"
# 分组和排序没有前一步可以对照，拿一个真正的数据库来对照。
if command -v sqlite3 > /dev/null; then
  $OUT/plan -dump > $OUT/data.sql
  for f in run plan; do
    (echo "PRAGMA case_sensitive_like = ON;"; cat $OUT/data.sql $f.sql) |
      sqlite3 :memory: > $OUT/sqlite.txt 2>&1
    $OUT/plan -run < $f.sql > $OUT/ours.txt 2>&1 || true
    if cmp -s $OUT/sqlite.txt $OUT/ours.txt; then
      echo "  $f.sql：和 sqlite3 的结果相同，$(wc -l < $OUT/ours.txt | tr -d ' ') 行"
    else
      echo "  $f.sql：和 sqlite3 的结果不同"; fail=1
    fi
  done
else
  echo "  没有 sqlite3，跳过和它的对照"
fi
# NULL 排在哪里 sqlite3 和 PostgreSQL 不一样，这里照 PostgreSQL：当作最大。
got=$($OUT/plan -run "SELECT id FROM users ORDER BY age, id" | tr '\n' ' ')
if [ "$got" != "3 6 1 4 5 2 " ]; then echo "  NULL 的排序不对：$got"; fail=1; fi
got=$($OUT/plan -run "SELECT age, count(*) FROM users GROUP BY age ORDER BY age DESC LIMIT 2" | tr '\n' ' ')
if [ "$got" != "|1 41|1 " ]; then echo "  NULL 的分组不对：$got"; fail=1; fi
echo "== 07 分析表"
$OUT/table | tail -12
[ $fail = 0 ] && echo "全部通过" || echo "有失败"
exit $fail
