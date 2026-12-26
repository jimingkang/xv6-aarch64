#include <stdarg.h>
#include "user/mygres/mygres.h"
#include "user/mygres/nodes.h"

// A log of what every function on the way of a statement does to which data:
// 'mygres trace on', or SET trace = on.  Lines collect in private memory, because most of them are
// written with the shared lock held; trace_flush() prints them without it.

#define TRACE_LINE 240U
#define TRACE_TEXT 100U           /* of a row */

static struct shm_state *trace_shm;
static char process[24];
static char lines[32768];
static uint used, lost;

void
trace_start(struct database *db, char *name, int number)
{
  trace_shm = db->shm;
  format_text(process, sizeof(process), number < 0 ? "%s" : "%s %d", name, number);
}

int
trace_enabled(void)
{
  return trace_shm && trace_shm->trace;
}

// depth: how far the function is down the call chain.
void
trace_line(const char *function, uint depth, char *format, ...)
{
  char text[TRACE_LINE];
  va_list ap;
  if(sizeof(lines) - used < TRACE_LINE + 160){
    lost++;
    return;
  }
  va_start(ap, format);
  format_list(text, sizeof(text), format, ap);
  va_end(ap);
  for(char *p = text; *p; p++)
    if((uchar)*p < ' ')
      *p = ' ';                   // a statement may have several lines
  uint start = used;
  used += format_text(&lines[used], 40, "[%s] ", process);
  while(used - start < 16 + 2 * depth)
    lines[used++] = ' ';
  used += format_text(&lines[used], 40, "%s", (char *)function);
  do
    lines[used++] = ' ';
  while(used - start < 42);
  used += format_text(&lines[used], TRACE_LINE + 2, "%s\n", text);
}

// The caller must not hold the shared lock.
void
trace_flush(void)
{
  if(used == 0)
    return;
  if(lost)
    used += format_text(&lines[used], 80, "[%s] %d lines lost\n", process, lost);
  shared_lock(&trace_shm->trace_lock);
  write(1, lines, used);
  shared_unlock(&trace_shm->trace_lock);
  used = lost = 0;
}

// A row as text: table (value, value ...).  Lock held.  The result stays valid
// for one more call.
char *
trace_row(struct shm_state *s, struct db_row *row)
{
  static char text[2][TRACE_TEXT];
  static uint turn;
  struct value v[MAX_COLUMNS];
  struct table_def *t = catalog_by_id(s, row->table);
  char *out = text[turn = !turn];
  if(t == 0){
    format_text(out, TRACE_TEXT, "table %d key %l", row->table, row->key);
    return out;
  }
  uint n = format_text(out, TRACE_TEXT, "%s (", t->name);
  row_decode(t, row, v);
  for(uint i = 0; i < t->ncolumns; i++){
    char *from = "NULL";
    int length = v[i].null ? 4 : value_text(&v[i], &from);
    if(i)
      n += format_text(&out[n], TRACE_TEXT - n, ", ");
    for(int j = 0; j < length && n + 6 < TRACE_TEXT; j++)
      out[n++] = from[j];
    out[n] = 0;
  }
  format_text(&out[n], TRACE_TEXT - n, n + 6 < TRACE_TEXT ? ")" : "...)");
  return out;
}

// The key of a row or, with a column, of a value in a unique index.  Lock held.
char *
trace_key(struct shm_state *s, uint32 table, uint32 column, uint64 key)
{
  static char text[2 * NAME_LEN + 40];
  struct table_def *t = catalog_by_id(s, table);
  if(t && column)
    format_text(text, sizeof(text), "%s.%s value", t->name,
                t->columns[column - 1].name);
  else if(t && t->rowkey >= 0)
    format_text(text, sizeof(text), "%s %s=%l", t->name,
                t->columns[t->rowkey].name, order_key_number(key));
  else
    format_text(text, sizeof(text), "%s row %l", t ? t->name : "?", key);
  return text;
}
