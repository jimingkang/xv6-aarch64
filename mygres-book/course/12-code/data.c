// 表里的数据。一行写成一个字符串，列之间用 | 隔开，空着的是 NULL。
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "lexer.h"
#include "catalog.h"
#include "value.h"

static struct {
  const char *table;
  const char *rows[8];
} data[] = {
  { "users",  { "1|ann|30|true", "2|bob||false", "3|carol|25|true",
                "4|dave|30|", "5|Eve|41|false", "6|frank|25|true" } },
  { "orders", { "1|1|100|book", "2|1|250|", "3|3|80|pen", "4|5|300|desk",
                "5|5|40|ink", "6|2|120|" } },
};

struct value *
table_rows(struct table_def *t, int *nrows)
{
  const char **rows = 0;
  int n = 0;
  for(unsigned i = 0; i < sizeof(data) / sizeof(data[0]); i++)
    if(strcmp(data[i].table, t->name) == 0)
      rows = data[i].rows;
  while(rows && n < 8 && rows[n])
    n++;
  struct value *values = calloc(n * t->ncolumns + 1, sizeof(*values));
  for(int r = 0; r < n; r++){
    const char *p = rows[r];
    for(int c = 0; c < t->ncolumns; c++){
      struct value *v = &values[r * t->ncolumns + c];
      int len = strcspn(p, "|");
      v->type = t->columns[c].type;
      v->null = len == 0;
      memcpy(v->text, p, len);
      if(v->type == TYPE_INTEGER)
        v->number = atol(v->text);
      else if(v->type == TYPE_BOOLEAN)
        v->number = strcmp(v->text, "true") == 0;
      p += len + (p[len] == '|');
    }
  }
  *nrows = n;
  return values;
}

void
dump_data(void)
{
  for(unsigned i = 0; i < sizeof(data) / sizeof(data[0]); i++){
    struct table_def *t = find_table(data[i].table);
    int n;
    struct value *rows = table_rows(t, &n);
    printf("CREATE TABLE %s (", t->name);
    for(int c = 0; c < t->ncolumns; c++)
      printf("%s%s %s", c ? ", " : "", t->columns[c].name,
             type_name(t->columns[c].type));
    printf(");\n");
    for(int r = 0; r < n; r++){
      printf("INSERT INTO %s VALUES (", t->name);
      for(int c = 0; c < t->ncolumns; c++){
        struct value *v = &rows[r * t->ncolumns + c];
        printf("%s", c ? ", " : "");
        if(v->null)
          printf("NULL");
        else if(v->type == TYPE_TEXT)
          printf("'%s'", v->text);
        else
          printf("%s", v->text);
      }
      printf(");\n");
    }
  }
}
