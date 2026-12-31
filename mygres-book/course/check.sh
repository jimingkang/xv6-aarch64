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
${CC% -Wall*} -I08-bison -o $OUT/sql-bison $OUT/sql.tab.c 08-bison/tree.c 08-bison/lexer.c

# 后一步原样复制前一步的文件：复制来的必须一字不差。
same() {
  cmp -s "$1" "$2" || { echo "不同：$1 $2"; fail=1; }
}
for d in 02-rules 03-loops 04-tree 05-operators 06-statements 07-table 08-bison; do
  same 01-lexer/lexer.h $d/lexer.h
  same 01-lexer/lexer.c $d/lexer.c
done
same 06-statements/tree.h 08-bison/tree.h
same 06-statements/tree.c 08-bison/tree.c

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
echo "== 07 分析表"
$OUT/table | tail -12
[ $fail = 0 ] && echo "全部通过" || echo "有失败"
exit $fail
