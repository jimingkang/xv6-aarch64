#include "user/mygres/mygres.h"
#include "user/mygres/nodes.h"

// Column values and how a row stores them.
//
// db_row.data is a bitmap of the NULL columns (2 bytes), then the other columns in
// order, without gaps: numbers of a fixed width in little endian order, a uuid as
// 16 bytes, and the others as a length and the bytes.  The length takes one byte
// below 128, else two, the high bit being set in the first.  Columns missing at
// the end are NULL.

static struct type {
  uint32 oid;
  char *name;
  short width;                    // -1: of variable length
  char category;                  // as in PostgreSQL's pg_type
  char key;                       // sorts like its number: can be db_row.key
} types[] = {
  { TYPE_BOOL, "boolean", 1, 'B', 1 },
  { TYPE_INT2, "smallint", 2, 'N', 1 },
  { TYPE_INT4, "integer", 4, 'N', 1 },
  { TYPE_INT8, "bigint", 8, 'N', 1 },
  { TYPE_NUMERIC, "numeric", -1, 'N', 0 },
  { TYPE_FLOAT4, "real", 4, 'N', 0 },
  { TYPE_FLOAT8, "double precision", 8, 'N', 0 },
  { TYPE_TEXT, "text", -1, 'S', 0 },
  { TYPE_VARCHAR, "character varying", -1, 'S', 0 },
  { TYPE_BPCHAR, "character", -1, 'S', 0 },
  { TYPE_BYTEA, "bytea", -1, 'U', 0 },
  { TYPE_DATE, "date", 4, 'D', 1 },
  { TYPE_TIME, "time without time zone", 8, 'D', 1 },
  { TYPE_TIMESTAMP, "timestamp without time zone", 8, 'D', 1 },
  { TYPE_TIMESTAMPTZ, "timestamp with time zone", 8, 'D', 1 },
  { TYPE_UUID, "uuid", 16, 'U', 0 },
  { TYPE_UNKNOWN, "unknown", -1, 'X', 0 },
};

static struct type *
find_type(uint32 oid)
{
  for(uint i = 0; i < sizeof(types) / sizeof(types[0]); i++)
    if(types[i].oid == oid)
      return &types[i];
  return &types[sizeof(types) / sizeof(types[0]) - 1];
}

int type_known(uint32 type) { return find_type(type)->oid == type; }
int type_width(uint32 type) { return find_type(type)->width; }
int type_category(uint32 type) { return find_type(type)->category; }
int type_is_key(uint32 type) { return find_type(type)->key; }
char *type_name(uint32 type) { return find_type(type)->name; }

int
is_real(uint32 type)
{
  return type == TYPE_FLOAT4 || type == TYPE_FLOAT8;
}

// Is the value in text rather than in number or real?
static int
in_text(uint32 type)
{
  return type_width(type) < 0 || type == TYPE_UUID;
}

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

// ---- rows ----

int
row_encode(struct table_def *t, struct value *values, struct db_row *row)
{
  uint pos = 2, nulls = 0;
  for(uint i = 0; i < t->ncolumns; i++){
    struct value *v = &values[i];
    uint32 type = t->columns[i].type;
    if(v->null){
      if(t->columns[i].not_null)
        return fail("23502", "null value in column \"%s\" of relation \"%s\" "
                    "violates not-null constraint", t->columns[i].name, t->name);
      nulls |= 1U << i;
      continue;
    }
    int width = type_width(type);
    uint n = width < 0 ? v->length : (uint)width;
    uint head = width >= 0 ? 0 : n < 128 ? 1 : 2;
    if(n > ROW_DATA || pos + head + n > ROW_DATA)
      return fail("54000", "row is too big: the columns of a row must fit "
                           "into %d bytes", (int)ROW_DATA);
    if(head == 2)
      row->data[pos++] = 0x80 | n >> 8;
    if(head)
      row->data[pos++] = n;
    if(in_text(type))
      memmove(row->data + pos, v->text, n);
    else if(type == TYPE_FLOAT4){
      float f = v->real;
      memmove(row->data + pos, &f, n);
    } else
      memmove(row->data + pos, &v->number, n);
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
    uchar *p = row->data + pos;
    memset(v, 0, sizeof(*v));
    v->type = t->columns[i].type;
    v->null = (nulls >> i & 1) || pos >= row->length;
    if(v->null)
      continue;
    int width = type_width(v->type);
    uint n = width;
    if(width < 0){
      n = *p++;
      if(n & 0x80)
        n = (n & 0x7f) << 8 | *p++;
    }
    if(in_text(v->type)){
      v->length = n;
      v->text = (char *)p;
    } else if(v->type == TYPE_FLOAT4){
      float f;
      memmove(&f, p, n);
      v->real = f;
    } else {
      memmove(&v->number, p, n);
      if(n == 2)
        v->number = (short)v->number;
      if(n == 4)
        v->number = (int)v->number;
    }
    pos = p - row->data + n;
  }
}

// ---- text ----

static int
same_word(struct value *v, char *word)
{
  uint i = 0;
  for(; i < v->length && word[i]; i++)
    if((v->text[i] | 0x20) != word[i])
      return 0;
  return i == v->length && word[i] == 0;
}

static int
hex_digit(int c)
{
  if(c >= '0' && c <= '9')
    return c - '0';
  c |= 0x20;
  return c >= 'a' && c <= 'f' ? c - 'a' + 10 : -1;
}

static char *
put_hex(char *out, uchar *p, uint n)
{
  static char digits[] = "0123456789abcdef";
  for(uint i = 0; i < n; i++){
    *out++ = digits[p[i] >> 4];
    *out++ = digits[p[i] & 15];
  }
  return out;
}

// The text form of a value, which stays valid until the next call.  Returns the
// length, or -1 if there is no memory.
int
value_text(struct value *v, char **text)
{
  static char buffer[2 * ROW_DATA + 2];
  struct numeric n;
  char *p = buffer;
  uchar *from = (uchar *)v->text;
  *text = buffer;
  switch(v->type){
  case TYPE_BOOL:
    buffer[0] = v->number ? 't' : 'f';
    return 1;
  case TYPE_INT2: case TYPE_INT4: case TYPE_INT8:
    return format_text(buffer, sizeof(buffer), "%l", v->number);
  case TYPE_FLOAT4: case TYPE_FLOAT8:
    return real_format(v->real, v->type, buffer);
  case TYPE_NUMERIC:
    numeric_unpack(v, &n);
    return numeric_format(&n, buffer);
  case TYPE_DATE: case TYPE_TIME: case TYPE_TIMESTAMP: case TYPE_TIMESTAMPTZ:
    return datetime_format(v->number, v->type, buffer);
  case TYPE_UUID:
    for(uint i = 0; i < 16; i++){
      if(i == 4 || i == 6 || i == 8 || i == 10)
        *p++ = '-';
      p = put_hex(p, &from[i], 1);
    }
    return p - buffer;
  case TYPE_BYTEA:
    if(v->length > ROW_DATA && (p = *text = palloc(2 * v->length + 2)) == 0)
      return -1;
    *p++ = '\\';
    *p++ = 'x';
    put_hex(p, from, v->length);
    return 2 * v->length + 2;
  }
  *text = v->text;
  return v->length;
}

static int
bad_text(struct value *v, uint32 type)
{
  char shown[40];
  uint n = v->length < sizeof(shown) ? v->length : sizeof(shown) - 1;
  memmove(shown, v->text, n);
  shown[n] = 0;
  return fail(type_category(type) == 'D' ? "22007" : "22P02",
              "invalid input syntax for type %s: \"%s\"", type_name(type), shown);
}

static int
out_of_range(uint32 type)
{
  if(type_category(type) == 'D')
    return fail("22008", "date/time field value out of range");
  return fail("22003", "value is out of range for type %s", type_name(type));
}

static int
parse_bytes(struct value *in, struct value *out)
{
  char *p = in->text, *end = p + in->length, *q;
  if((out->text = q = palloc(in->length)) == 0)
    return -1;
  if(in->length >= 2 && p[0] == '\\' && p[1] == 'x'){
    for(p += 2; p < end; p += 2){
      int high = hex_digit(p[0]), low = p + 1 < end ? hex_digit(p[1]) : -1;
      if(high < 0 || low < 0)
        return bad_text(in, TYPE_BYTEA);
      *q++ = high << 4 | low;
    }
  } else
    while(p < end){               // \\ and \ooo, everything else as it is
      if(*p != '\\')
        *q++ = *p++;
      else if(p + 1 < end && p[1] == '\\'){
        *q++ = '\\';
        p += 2;
      } else if(p + 3 < end && p[1] >= '0' && p[1] <= '3' && p[2] >= '0' &&
                p[2] <= '7' && p[3] >= '0' && p[3] <= '7'){
        *q++ = (p[1] - '0') << 6 | (p[2] - '0') << 3 | (p[3] - '0');
        p += 4;
      } else
        return bad_text(in, TYPE_BYTEA);
    }
  out->length = q - out->text;
  return 0;
}

static int
parse_uuid(struct value *in, struct value *out)
{
  uint n = 0;
  if((out->text = palloc(16)) == 0)
    return -1;
  for(uint i = 0; i < in->length; i++){
    int digit = hex_digit(in->text[i]);
    if(in->text[i] == '-' && n && n % 4 == 0 && in->text[i - 1] != '-')
      continue;
    if(digit < 0 || n == 32)
      return bad_text(in, TYPE_UUID);
    out->text[n / 2] |= n % 2 ? digit : digit << 4;
    n++;
  }
  out->length = 16;
  return n == 32 ? 0 : bad_text(in, TYPE_UUID);
}

static int
fits_type(int64 n, uint32 type)
{
  return type == TYPE_INT2 ? n == (short)n : type == TYPE_INT4 ? n == (int)n : 1;
}

static int
from_text(struct value *in, uint32 type, struct value *out)
{
  struct numeric n;
  int r = 0;
  switch(type){
  case TYPE_BOOL:
    out->number = same_word(in, "true") || same_word(in, "t") ||
                  same_word(in, "yes") || same_word(in, "on") ||
                  (in->length == 1 && in->text[0] == '1');
    return out->number || same_word(in, "false") || same_word(in, "f") ||
           same_word(in, "no") || same_word(in, "off") ||
           (in->length == 1 && in->text[0] == '0') ? 0 : bad_text(in, type);
  case TYPE_INT2: case TYPE_INT4: case TYPE_INT8:
    r = parse_int(in->text, in->length, &out->number);
    if(r == 0 && !fits_type(out->number, type))
      r = -2;
    break;
  case TYPE_FLOAT4: case TYPE_FLOAT8:
    r = real_parse(in->text, in->length, type, &out->real);
    break;
  case TYPE_NUMERIC:
    if((r = numeric_parse(in->text, in->length, &n)) == 0)
      return numeric_pack(&n, out);
    break;
  case TYPE_DATE: case TYPE_TIME: case TYPE_TIMESTAMP: case TYPE_TIMESTAMPTZ:
    r = datetime_parse(in->text, in->length, type, &out->number);
    break;
  case TYPE_BYTEA:
    return parse_bytes(in, out);
  case TYPE_UUID:
    return parse_uuid(in, out);
  }
  return r == 0 ? 0 : r == -1 ? bad_text(in, type) : out_of_range(type);
}

// ---- conversion ----

static uint
trimmed(struct value *v)
{
  uint n = v->length;
  while(n && v->text[n - 1] == ' ')
    n--;
  return n;
}

static int
to_text(struct value *in, uint32 type, struct value *out)
{
  char *text;
  int n;
  if(type_category(in->type) == 'S' || in->type == TYPE_UNKNOWN){
    if(in->type == TYPE_BPCHAR && type != TYPE_BPCHAR)
      out->length = trimmed(in);
    return 0;
  }
  if(in->type == TYPE_BOOL){      // t and f are only for clients
    out->text = in->number ? "true" : "false";
    out->length = in->number ? 4 : 5;
    return 0;
  }
  if((n = value_text(in, &text)) < 0 || (out->text = palloc(n)) == 0)
    return -1;
  memmove(out->text, text, n);
  out->length = n;
  return 0;
}

// The nearest integer, the even one if there are two.
static int
round_real(double v, int64 *out)
{
  if(!(v >= -9223372036854775808.0 && v < 9223372036854775808.0))
    return -1;
  int64 n = v;
  double rest = v - n;
  if(rest > 0.5 || (rest == 0.5 && (n & 1)))
    n++;
  if(rest < -0.5 || (rest == -0.5 && (n & 1)))
    n--;
  *out = n;
  return 0;
}

static int
number_cast(struct value *in, uint32 type, struct value *out)
{
  struct numeric n;
  char text[NUM_WIDTH];
  if(type_width(type) > 0 && !is_real(type)){             // to an integer
    if(in->type == TYPE_NUMERIC){
      numeric_unpack(in, &n);
      if(numeric_to_int(&n, &out->number) < 0)
        return out_of_range(type);
    } else if(is_real(in->type) && round_real(in->real, &out->number) < 0)
      return out_of_range(type);
    return fits_type(out->number, type) ? 0 : out_of_range(type);
  }
  if(type == TYPE_NUMERIC){
    if(is_real(in->type)){
      uint size = real_format_digits(in->real, in->type,
                                     in->type == TYPE_FLOAT4 ? 6 : 15, text);
      if(numeric_parse(text, size, &n) < 0)
        return fail("0A000", "cannot convert this number to numeric");
    } else
      numeric_from_int(in->number, &n);
    return numeric_pack(&n, out);
  }
  if(in->type == TYPE_NUMERIC){
    numeric_unpack(in, &n);
    return real_parse(text, numeric_format(&n, text), type, &out->real) < 0 ?
           out_of_range(type) : 0;
  }
  if(!is_real(in->type))
    out->real = in->number;
  if(type == TYPE_FLOAT4){
    float f = is_real(in->type) ? (float)in->real : (float)in->number;
    if(is_real(in->type) && ((f - f != 0 && in->real - in->real == 0) ||
                             (f == 0 && in->real != 0)))
      return out_of_range(type);
    out->real = f;
  }
  return 0;
}

static int
datetime_cast(struct value *in, uint32 type, struct value *out)
{
  int64 n = in->number, days = n / DAY_US - (n % DAY_US < 0);
  if(in->type == TYPE_DATE)
    out->number = n * DAY_US;
  else if(type == TYPE_DATE)
    out->number = days;
  else if(type == TYPE_TIME)
    out->number = n - days * DAY_US;
  return 0;                       // with and without zone are the same in UTC
}

// Convert to another type.  analyze.c has checked that it makes sense.
int
value_cast(struct value *v, uint32 type, struct value *out)
{
  struct value in = *v;
  *out = in;
  out->type = type;
  if(in.null || in.type == type)
    return 0;
  if(type_category(type) == 'S')
    return to_text(&in, type, out);
  if(type_category(in.type) == 'S' || in.type == TYPE_UNKNOWN){
    out->number = 0;
    return from_text(&in, type, out);
  }
  if(type == TYPE_BOOL){
    out->number = in.number != 0;
    return 0;
  }
  return type_category(type) == 'D' ? datetime_cast(&in, type, out) :
         number_cast(&in, type, out);
}

// Apply the limit of varchar(n), char(n) or numeric(p, s).  An explicit cast cuts
// text off, storing it does not.
int
value_fit(struct value *from, int typmod, int explicit, struct value *out)
{
  struct value in = *from, *v = &in;            // out may be the same
  *out = in;
  if(v->null || typmod < 4)
    return 0;
  if(v->type == TYPE_NUMERIC){
    struct numeric n;
    int precision = (typmod - 4) >> 16, scale = (typmod - 4) & 0xffff;
    uint whole = 0;
    numeric_unpack(v, &n);
    if(numeric_round(&n, scale) < 0)
      return -1;
    // Is there a digit at or above 10^(precision - scale)?
    static int power[] = { 1000, 100, 10, 1 };
    while(whole < 4 * NUM_WHOLE && n.d[whole / 4] / power[whole % 4] % 10 == 0)
      whole++;
    if((int)(4 * NUM_WHOLE - whole) > precision - scale)
      return fail("22003", "numeric field overflow: a field with precision %d, "
                           "scale %d must round to an absolute value less than "
                           "10^%d", precision, scale, precision - scale);
    return numeric_pack(&n, out);
  }
  if(v->type != TYPE_VARCHAR && v->type != TYPE_BPCHAR)
    return 0;
  uint limit = typmod - 4, chars = 0, end = v->length;
  for(uint i = 0; i < v->length; i++)
    if((v->text[i] & 0xc0) != 0x80 && chars++ == limit){
      end = i;
      break;
    }
  if(end < v->length){
    for(uint i = end; !explicit && i < v->length; i++)
      if(v->text[i] != ' ')
        return fail("22001", "value too long for type %s(%d)", type_name(v->type),
                    (int)limit);
    out->length = end;
    return 0;
  }
  if(v->type == TYPE_BPCHAR && chars < limit){
    if((out->text = palloc(v->length + limit - chars)) == 0)
      return -1;
    memmove(out->text, v->text, v->length);
    memset(out->text + v->length, ' ', limit - chars);
    out->length = v->length + limit - chars;
  }
  return 0;
}

// ---- order ----

// Both not null and of comparable types.
int
value_compare(struct value *a, struct value *b)
{
  if(a->type == TYPE_NUMERIC){
    struct numeric x, y;
    numeric_unpack(a, &x);
    numeric_unpack(b, &y);
    return numeric_compare(&x, &y);
  }
  if(is_real(a->type)){           // NaN is larger than everything
    if(a->real != a->real || b->real != b->real)
      return (a->real != a->real) - (b->real != b->real);
    return a->real < b->real ? -1 : a->real > b->real;
  }
  if(!in_text(a->type))
    return a->number < b->number ? -1 : a->number > b->number;
  uint m = a->length, n = b->length;
  if(a->type == TYPE_BPCHAR && b->type == TYPE_BPCHAR){
    m = trimmed(a);
    n = trimmed(b);
  }
  int r = memcmp(a->text, b->text, m < n ? m : n);
  return r ? r : m < n ? -1 : m > n;
}

// A number that stands for the value in an index: smaller values never have a
// larger one.  Different values may have the same, except for integers.
uint64
value_key(struct value *v)
{
  union { double real; uint64 bits; } u;
  uint64 key = 0;
  if(v->type == TYPE_NUMERIC || is_real(v->type)){
    u.real = v->real;
    if(v->type == TYPE_NUMERIC){
      struct numeric n;
      char text[NUM_WIDTH];
      numeric_unpack(v, &n);
      real_parse(text, numeric_format(&n, text), TYPE_FLOAT8, &u.real);
    }
    if(u.real != u.real)
      return ~0UL;
    if(u.real == 0)               // there are two zeros
      return 1UL << 63;
    return u.bits >> 63 ? ~u.bits : u.bits | 1UL << 63;
  }
  if(!in_text(v->type))
    return order_key(v->number);
  uint n = v->type == TYPE_BPCHAR ? trimmed(v) : v->length;
  for(uint i = 0; i < 8; i++)     // the first 8 bytes, as a number
    key = key << 8 | (i < n ? (uchar)v->text[i] : 0);
  return key;
}

// Equal values have equal numbers; different ones hardly ever.
uint64
value_hash(struct value *v)
{
  uint64 key = value_key(v);
  if(!in_text(v->type) || v->type == TYPE_NUMERIC)
    return key;
  uint n = v->type == TYPE_BPCHAR ? trimmed(v) : v->length;
  return key ^ (uint64)hash_bytes(v->text, n) << 32;
}
