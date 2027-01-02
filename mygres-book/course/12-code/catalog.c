#include <string.h>
#include "catalog.h"

static struct table_def tables[] = {
  { "users", 4, { { "id", TYPE_INTEGER }, { "name", TYPE_TEXT },
                  { "age", TYPE_INTEGER }, { "ok", TYPE_BOOLEAN } } },
  { "orders", 4, { { "id", TYPE_INTEGER }, { "user_id", TYPE_INTEGER },
                   { "amount", TYPE_INTEGER }, { "note", TYPE_TEXT } } },
};

struct table_def *
find_table(const char *name)
{
  for(unsigned i = 0; i < sizeof(tables) / sizeof(tables[0]); i++)
    if(strcmp(tables[i].name, name) == 0)
      return &tables[i];
  return 0;
}

int
find_column(struct table_def *t, const char *name)
{
  for(int i = 0; i < t->ncolumns; i++)
    if(strcmp(t->columns[i].name, name) == 0)
      return i;
  return -1;
}

const char *
type_name(int type)
{
  static const char *names[] = { "unknown", "integer", "text", "boolean" };
  return names[type];
}
