# 六个步骤各是一个独立的 C 文件，各编译成一个程序。
#
#   make            编译到 build/
#   make check      编译，然后运行 check.py 里的全部对照
#   make clean

CC ?= cc
# 第 2、3 步删减过的 parse_primary 里，变量 n 在报错的那个分支没有赋值（die 不返回，
# 但编译器不知道）。为了让这几行和 mjavac.c 保持一字不差，这里关掉这一个警告。
CFLAGS ?= -O2 -Wall -Wextra -Wno-unused-parameter -Wno-sometimes-uninitialized

STEPS := 1-lexer 2-six-rules 3-precedence 4-expressions 5-statements 6-classes

all: $(STEPS:%=build/%)

build/%: %.c
	@mkdir -p build
	$(CC) $(CFLAGS) -o $@ $<

check: all
	python3 check.py

clean:
	rm -rf build

.PHONY: all check clean
