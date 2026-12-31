# 十一个步骤各是一个独立的 C 文件，各编译成一个程序。
#
#   make            编译到 build/（连同对照用的 mjavac 和运行 class 文件用的 mjvm-host）
#   make check      编译，然后运行 check.py 里的全部对照
#   make clean

CC ?= cc
# 第 2、3 步删减过的 parse_primary 里，变量 n 在报错的那个分支没有赋值（die 不返回，
# 但编译器不知道）。为了让这几行和 mjavac.c 保持一字不差，这里关掉这一个警告。
# 第 7 步以后有 mjavac.c 的这种写法：(CPE){.tag = 7, .a = n}，没写到的成员就是 0，
# -Wextra 会为它报 missing-field-initializers，同样关掉。
CFLAGS ?= -O2 -Wall -Wextra -Wno-unused-parameter -Wno-sometimes-uninitialized \
          -Wno-missing-field-initializers

STEPS := 1-lexer 2-six-rules 3-precedence 4-expressions 5-statements 6-classes \
         7-classfile 8-arithmetic 9-variables 10-branches 11-objects

all: $(STEPS:%=build/%) build/mjavac build/mjvm-host

# 真正的编译器和虚拟机，check.py 拿它们作对照
build/mjavac: ../javac/mjavac.c
	@mkdir -p build
	$(CC) -O2 -o $@ $<

build/mjvm-host: ../jvm/mjvm.c ../jvm/plat_host.c ../jvm/plat.h
	@mkdir -p build
	$(CC) -O2 -pthread -o $@ ../jvm/mjvm.c ../jvm/plat_host.c

build/%: %.c
	@mkdir -p build
	$(CC) $(CFLAGS) -o $@ $<

check: all
	python3 check.py

clean:
	rm -rf build

.PHONY: all check clean
