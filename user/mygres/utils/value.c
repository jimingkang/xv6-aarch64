#include "user/mygres/mygres.h"
#include "user/mygres/nodes.h"

// Column values and how a row stores them.
//
// db_row.data is a bitmap of the NULL columns (2 bytes), then the other columns
// in order: boolean 1 byte, integer 4, bigint 8, text 1 byte length and the bytes.

// Order int64 like unsigned numbers.
uint64
order_key(int64 n)
{
  return (uint64)n ^ (1UL << 63);
}

int64
order_key_number(uint64 key)
{
  return key ^ (1UL << 63);
}

static uint
type_width(uint32 type)
{
  return type == TYPE_BOOL ? 1 : type == TYPE_INT4 ? 4 : 8;
}

int
row_encode(struct table_def *t, struct value *values, struct db_row *row)
{
  uint pos = 2, nulls = 0;
  for(uint i = 0; i < t->ncolumns; i++){
    struct value *v = &values[i];
    if(v->null){
      if(t->columns[i].not_null)
        return fail("23502", "null value in column \"%s\" of relation \"%s\" "
                    "violates not-null constraint", t->columns[i].name, t->name);
      nulls |= 1U << i;
      continue;
    }
    int text = t->columns[i].type == TYPE_TEXT;
    uint n = text ? v->length + 1 : type_width(t->columns[i].type);
    if(pos + n > ROW_DATA)
      return fail("54000", "row is too big: the columns of a row must fit "
                           "into %d bytes", ROW_DATA);
    if(text){
      row->data[pos] = v->length;
      memmove(row->data + pos + 1, v->text, v->length);
    } else
      memmove(row->data + pos, &v->number, n);  // little endian
    pos += n;
  }
  row->data[0] = nulls;
  row->data[1] = nulls >> 8;
  row->length = pos;
  return 0;
}

// Text points into the row.
void
row_decode(struct table_def *t, struct db_row *row, struct value *values)
{
  uint pos = 2, nulls = row->data[0] | row->data[1] << 8;
  for(uint i = 0; i < t->ncolumns; i++){
    struct value *v = &values[i];
    memset(v, 0, sizeof(*v));
    v->type = t->columns[i].type;
    v->null = (nulls >> i & 1) || pos >= ROW_DATA;
    if(v->null)
      continue;
    if(v->type == TYPE_TEXT){
      v->length = row->data[pos];
      v->text = (char *)row->data + pos + 1;
      pos += 1 + v->length;
      continue;
    }
    uint n = type_width(v->type);
    memmove(&v->number, row->data + pos, n);
    if(n == 4)
      v->number = (int)v->number;
    pos += n;
  }
}

char *
type_name(uint32 type)
{
  switch(type){
  case TYPE_BOOL: return "boolean";
  case TYPE_INT4: return "integer";
  case TYPE_INT8: return "bigint";
  case TYPE_TEXT: return "text";
  }
  return "unknown";
}

static int
same_word(struct value *v, char *word)
{
  uint i = 0;
  for(; i < v->length && word[i]; i++)
    if((v->text[i] | 0x20) != word[i])
      return 0;
  return i == v->length && word[i] == 0;
}

// The text form of a value.  buffer (24 bytes) holds it if v is not text itself.
// Returns the length.
int
value_text(struct value *v, char *buffer, char **text)
{
  *text = buffer;
  if(v->type == TYPE_INT4 || v->type == TYPE_INT8)
    return format_text(buffer, 24, "%l", v->number);
  if(v->type == TYPE_BOOL){
    buffer[0] = v->number ? 't' : 'f';
    return 1;
  }
  *text = v->text;
  return v->length;
}

// Convert between any two types that make sense.
int
value_cast(struct value *v, uint32 type, struct value *out)
{
  struct value in = *v;
  *out = in;
  out->type = type;
  if(in.null || in.type == type)
    return 0;
  int from_text = in.type == TYPE_TEXT || in.type == TYPE_UNKNOWN;
  if(type == TYPE_TEXT){
    if(from_text)
      return 0;
    char *text, *buffer = palloc(24);
    if(buffer == 0)
      return -1;
    out->length = value_text(&in, buffer, &text);
    out->text = text;
    if(in.type == TYPE_BOOL){     // t and f are only for clients
      out->text = in.number ? "true" : "false";
      out->length = in.number ? 4 : 5;
    }
    return 0;
  }
  if(type == TYPE_BOOL){
    if(from_text){
      out->number = same_word(&in, "true") || same_word(&in, "t") ||
                    same_word(&in, "yes") || same_word(&in, "on") ||
                    (in.length == 1 && in.text[0] == '1');
      if(out->number || same_word(&in, "false") || same_word(&in, "f") ||
         same_word(&in, "no") || same_word(&in, "off") ||
         (in.length == 1 && in.text[0] == '0'))
        return 0;
    } else {
      out->number = in.number != 0;
      return 0;
    }
  } else if(from_text){
    int r = parse_int(in.text, in.length, &out->number);
    if(r == -2)
      return fail("22003", "value is out of range for type %s", type_name(type));
    if(r == 0)
      goto range;
  } else
    goto range;
  char shown[40];
  uint n = in.length < sizeof(shown) ? in.length : sizeof(shown) - 1;
  memmove(shown, in.text, n);
  shown[n] = 0;
  return fail("22P02", "invalid input syntax for type %s: \"%s\"",
              type_name(type), shown);
range:
  if(type == TYPE_INT4 && out->number != (int)out->number)
    return fail("22003", "integer out of range");
  return 0;
}

// Both not null and of comparable types.
int
value_compare(struct value *a, struct value *b)
{
  if(a->type != TYPE_TEXT)
    return a->number < b->number ? -1 : a->number > b->number;
  uint n = a->length < b->length ? a->length : b->length;
  int r = memcmp(a->text, b->text, n);
  return r ? r : a->length < b->length ? -1 : a->length > b->length;
}
