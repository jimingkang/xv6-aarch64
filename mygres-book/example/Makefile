# Needs bison, flex and a C compiler.  Everything made here goes to OUT.
OUT ?= /tmp/mygres-bison
SQL ?= UPDATE users SET age = age + 1 WHERE id = 1

run: $(OUT)/update
	@$(OUT)/update "$(SQL)"

trace: $(OUT)/update
	@$(OUT)/update "$(SQL)" trace 2>&1

$(OUT)/update: update.y update.l update.h
	@mkdir -p $(OUT)
	bison -d -v -t -o $(OUT)/update.tab.c update.y
	flex -o $(OUT)/lex.yy.c update.l
	$(CC) -w -I. -I$(OUT) -o $@ $(OUT)/update.tab.c $(OUT)/lex.yy.c

.PHONY: run trace
