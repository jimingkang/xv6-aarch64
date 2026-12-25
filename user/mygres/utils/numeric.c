#include "user/mygres/mygres.h"
#include "user/mygres/nodes.h"

// Decimal numbers, exact up to 128 digits before and 64 after the point.
//
// struct numeric has the point at a fixed position, which makes the arithmetic
// that of primary school in base 10000.  A row has only the digits that are
// needed, as in PostgreSQL:
//
//   byte 0       sign in the high bit, scale
//   byte 1       exponent of the first digit plus 128, in powers of 10000
//   then         2 bytes for each digit of base 10000

static int
overflow(void)
{
  return fail("22003", "value overflows numeric format");
}

static int
is_zero(struct numeric *a)
{
  for(uint i = 0; i < NUM_GROUPS; i++)
    if(a->d[i])
      return 0;
  return 1;
}

static int
compare_digits(struct numeric *a, struct numeric *b)
{
  for(uint i = 0; i < NUM_GROUPS; i++)
    if(a->d[i] != b->d[i])
      return a->d[i] < b->d[i] ? -1 : 1;
  return 0;
}

int
numeric_compare(struct numeric *a, struct numeric *b)
{
  if(a->negative != b->negative)
    return a->negative ? -1 : 1;
  int r = compare_digits(a, b);
  return a->negative ? -r : r;
}

// Add n to digit i and carry.
static int
add_at(struct numeric *a, int i, int n)
{
  for(; n; i--){
    if(i < 0)
      return overflow();
    a->d[i] += n;
    n = a->d[i] / 10000;
    a->d[i] %= 10000;
  }
  return 0;
}

// Keep scale digits after the point; a five is rounded away from zero.  Negative
// scales round before the point.
int
numeric_round(struct numeric *a, int scale)
{
  static int power[] = { 10000, 1000, 100, 10, 1 };
  if(scale < -(int)(4 * NUM_WHOLE))
    scale = -(int)(4 * NUM_WHOLE);
  int first = 4 * NUM_WHOLE + scale;          // decimal digit to drop
  a->scale = scale < 0 ? 0 : scale > (int)NUM_SCALE ? (int)NUM_SCALE : scale;
  if(first >= (int)(4 * NUM_GROUPS))
    return 0;
  int i = first / 4, unit = power[first % 4], rest = a->d[i] % unit;
  int up = rest / (unit / 10) >= 5;
  a->d[i] -= rest;
  for(uint j = i + 1; j < NUM_GROUPS; j++)
    a->d[j] = 0;
  if(up && add_at(a, i, unit) < 0)
    return -1;
  if(is_zero(a))
    a->negative = 0;
  return 0;
}

// 0 ok, -1 not a number, -2 too large.
int
numeric_parse(char *text, uint n, struct numeric *out)
{
  char *p = text, *end = text + n, *digits;
  int whole = 0, fraction = 0, exponent = 0, up = 0;
  memset(out, 0, sizeof(*out));
  while(p < end && (*p == ' ' || (*p >= '\t' && *p <= '\r')))
    p++;
  while(end > p && (end[-1] == ' ' || (end[-1] >= '\t' && end[-1] <= '\r')))
    end--;
  if(p < end && (*p == '-' || *p == '+'))
    out->negative = *p++ == '-';
  digits = p;
  for(; p < end && *p >= '0' && *p <= '9'; p++)
    whole++;
  if(p < end && *p == '.')
    for(p++; p < end && *p >= '0' && *p <= '9'; p++)
      fraction++;
  if(whole + fraction == 0)
    return -1;
  char *stop = p;
  if(p < end && (*p == 'e' || *p == 'E')){
    int negative = 0;
    if(++p < end && (*p == '-' || *p == '+'))
      negative = *p++ == '-';
    if(p == end)
      return -1;
    for(; p < end && *p >= '0' && *p <= '9'; p++)
      if(exponent < 10000)
        exponent = exponent * 10 + *p - '0';
    if(negative)
      exponent = -exponent;
  }
  if(p != end)
    return -1;
  int at = 4 * NUM_WHOLE - whole - exponent;  // decimal position of a digit
  for(p = digits; p < stop; p++){
    if(*p == '.')
      continue;
    int digit = *p - '0', i = at++;
    if(digit == 0)
      continue;
    if(i < 0)
      return -2;
    if(i >= (int)(4 * NUM_GROUPS)){
      up |= i == 4 * NUM_GROUPS && digit >= 5;
      continue;
    }
    static int power[] = { 1000, 100, 10, 1 };
    out->d[i / 4] += digit * power[i % 4];
  }
  int scale = fraction - exponent;
  out->scale = scale < 0 ? 0 : scale > (int)NUM_SCALE ? (int)NUM_SCALE : scale;
  if(up && add_at(out, NUM_GROUPS - 1, 1) < 0)
    return -2;
  if(is_zero(out))
    out->negative = 0;
  return 0;
}

// Returns the length; at most NUM_WIDTH.
uint
numeric_format(struct numeric *a, char *out)
{
  char *p = out;
  uint i = 0, last = 4 * NUM_WHOLE - 1;
  static int power[] = { 1000, 100, 10, 1 };
  if(a->negative)
    *p++ = '-';
  while(i < last && a->d[i / 4] / power[i % 4] % 10 == 0)
    i++;
  for(; i <= last + a->scale; i++){
    if(i == last + 1)
      *p++ = '.';
    *p++ = '0' + a->d[i / 4] / power[i % 4] % 10;
  }
  return p - out;
}

int
numeric_pack(struct numeric *a, struct value *out)
{
  uint first = 0, last = NUM_GROUPS;
  while(first < last && a->d[first] == 0)
    first++;
  while(last > first && a->d[last - 1] == 0)
    last--;
  memset(out, 0, sizeof(*out));
  out->type = TYPE_NUMERIC;
  out->length = 2 + 2 * (last - first);
  if((out->text = palloc(out->length)) == 0)
    return -1;
  out->text[0] = a->negative << 7 | a->scale;
  out->text[1] = NUM_WHOLE - 1 - first + 128;
  for(uint i = first; i < last; i++){
    out->text[2 + 2 * (i - first)] = a->d[i];
    out->text[3 + 2 * (i - first)] = a->d[i] >> 8;
  }
  return 0;
}

void
numeric_unpack(struct value *v, struct numeric *out)
{
  uchar *p = (uchar *)v->text;
  memset(out, 0, sizeof(*out));
  out->negative = p[0] >> 7;
  out->scale = p[0] & 127;
  uint i = NUM_WHOLE - 1 - (p[1] - 128);
  for(uint n = 2; n + 1 < v->length && i < NUM_GROUPS; n += 2)
    out->d[i++] = p[n] | p[n + 1] << 8;
}

void
numeric_from_int(int64 n, struct numeric *out)
{
  memset(out, 0, sizeof(*out));
  out->negative = n < 0;
  uint64 rest = n < 0 ? -(uint64)n : (uint64)n;
  for(uint i = NUM_WHOLE; rest; rest /= 10000)
    out->d[--i] = rest % 10000;
}

// Rounds.  -1 if it does not fit.
int
numeric_to_int(struct numeric *a, int64 *out)
{
  struct numeric r = *a;
  int64 n = 0;
  if(numeric_round(&r, 0) < 0)
    return -1;
  for(uint i = 0; i < NUM_WHOLE; i++)         // downwards, as in parse_int()
    if(__builtin_mul_overflow(n, 10000L, &n) ||
       __builtin_sub_overflow(n, (int64)r.d[i], &n))
      return -1;
  if(!r.negative && __builtin_sub_overflow(0L, n, &n))
    return -1;
  *out = n;
  return 0;
}

static int
add(struct numeric *a, struct numeric *b, int subtract, struct numeric *out)
{
  int negative = b->negative ^ subtract;
  int scale = a->scale > b->scale ? a->scale : b->scale;
  if(a->negative == negative){
    int carry = 0;
    for(int i = NUM_GROUPS - 1; i >= 0; i--){
      int n = a->d[i] + b->d[i] + carry;
      out->d[i] = n % 10000;
      carry = n / 10000;
    }
    if(carry)
      return overflow();
    out->negative = negative;
  } else {
    int swap = compare_digits(a, b) < 0, borrow = 0;
    struct numeric *x = swap ? b : a, *y = swap ? a : b;
    for(int i = NUM_GROUPS - 1; i >= 0; i--){
      int n = x->d[i] - y->d[i] - borrow;
      borrow = n < 0;
      out->d[i] = n + (borrow ? 10000 : 0);
    }
    out->negative = swap ? negative : a->negative;
  }
  if(is_zero(out))
    out->negative = 0;
  out->scale = scale;
  return 0;
}

static int
multiply(struct numeric *a, struct numeric *b, struct numeric *out)
{
  static int64 product[2 * NUM_GROUPS];
  int64 carry = 0;
  memset(product, 0, sizeof(product));
  for(uint i = 0; i < NUM_GROUPS; i++)
    for(uint j = 0; a->d[i] && j < NUM_GROUPS; j++)
      product[i + j] += a->d[i] * (int64)b->d[j];
  for(int i = 2 * NUM_GROUPS - 1; i >= 0; i--){
    product[i] += carry;
    carry = product[i] / 10000;
    product[i] %= 10000;
  }
  // Digit i + j stands for 10000 to the power of 2 * (NUM_WHOLE - 1) - (i + j).
  uint shift = NUM_WHOLE - 1;
  for(uint i = 0; i < shift; i++)
    if(product[i])
      return overflow();
  for(uint i = 0; i < NUM_GROUPS; i++)
    out->d[i] = product[i + shift];
  out->negative = a->negative ^ b->negative;
  if(product[NUM_GROUPS + shift] >= 5000 && add_at(out, NUM_GROUPS - 1, 1) < 0)
    return -1;
  return numeric_round(out, a->scale + b->scale);
}

static double
approximate(int *d, uint n)
{
  double r = 0;
  for(uint i = 0; i < n; i++)
    r = r * 10000 + d[i];
  return r;
}

// Long division.  The remainder has one digit more than a number.
static int
divide(struct numeric *a, struct numeric *b, int scale, struct numeric *out)
{
  int rest[NUM_GROUPS + 1], next = 0;
  double divisor = approximate(b->d, NUM_GROUPS);
  memset(rest, 0, sizeof(rest));
  // The digits of a, and then zeros for those after the point.
  for(uint i = 0; i <= NUM_GROUPS + (NUM_GROUPS - NUM_WHOLE); i++){
    memmove(rest, rest + 1, NUM_GROUPS * sizeof(rest[0]));
    rest[NUM_GROUPS] = i < NUM_GROUPS ? a->d[i] : 0;
    // The estimate is off by one at most, which shows in the sign of the rest.
    int digit = approximate(rest, NUM_GROUPS + 1) / divisor;
    for(int again = 1; again; ){
      int64 carry = 0;
      for(int j = NUM_GROUPS; j >= 0; j--){
        int64 n = rest[j] - (j ? digit * (int64)b->d[j - 1] : 0) + carry;
        carry = n < 0 ? -((9999 - n) / 10000) : n / 10000;
        rest[j] = n - carry * 10000;
      }
      again = carry < 0;
      if(again){                  // take one back
        int up = 0;
        for(int j = NUM_GROUPS; j >= 0; j--){
          int n = rest[j] + (j ? b->d[j - 1] : 0) + up;
          up = n >= 10000;
          rest[j] = n % 10000;
        }
        digit--;
        again = 0;
      }
    }
    int larger = rest[0] != 0;
    for(uint j = 1; !larger && j <= NUM_GROUPS; j++)
      if(rest[j] != b->d[j - 1]){
        larger = rest[j] > b->d[j - 1];
        break;
      } else if(j == NUM_GROUPS)
        larger = 1;
    if(larger){
      int borrow = 0;
      for(int j = NUM_GROUPS; j >= 0; j--){
        int n = rest[j] - (j ? b->d[j - 1] : 0) - borrow;
        borrow = n < 0;
        rest[j] = n + (borrow ? 10000 : 0);
      }
      digit++;
    }
    int at = (int)i - (int)(NUM_GROUPS - NUM_WHOLE);
    if(at < 0){
      if(digit)
        return overflow();
    } else if(at < (int)NUM_GROUPS)
      out->d[at] = digit;
    else
      next = digit;
  }
  out->negative = a->negative ^ b->negative;
  if(next >= 5000 && add_at(out, NUM_GROUPS - 1, 1) < 0)
    return -1;
  return numeric_round(out, scale);
}

// How many digits to give, as PostgreSQL does it: at least 16 that count.
static int
quotient_scale(struct numeric *a, struct numeric *b)
{
  uint i = 0, j = 0;
  while(i < NUM_GROUPS && a->d[i] == 0)
    i++;
  while(j < NUM_GROUPS && b->d[j] == 0)
    j++;
  int first = i < NUM_GROUPS ? a->d[i] : 0;
  int weight = i < NUM_GROUPS ? (int)j - (int)i : -(int)(NUM_WHOLE - 1 - j);
  if(first <= b->d[j])
    weight--;
  int scale = 16 - 4 * weight;
  if(scale < a->scale)
    scale = a->scale;
  if(scale < b->scale)
    scale = b->scale;
  return scale > (int)NUM_SCALE ? (int)NUM_SCALE : scale;
}

int
numeric_arithmetic(int op, struct numeric *a, struct numeric *b,
                   struct numeric *out)
{
  static struct numeric whole, part;
  memset(out, 0, sizeof(*out));
  if(op == '+' || op == '-')
    return add(a, b, op == '-', out);
  if(op == '*')
    return multiply(a, b, out);
  if(is_zero(b))
    return fail("22012", "division by zero");
  if(op == '/')
    return divide(a, b, quotient_scale(a, b), out);
  // a - trunc(a / b) * b
  memset(&whole, 0, sizeof(whole));
  if(divide(a, b, NUM_SCALE, &whole) < 0)
    return -1;
  for(uint i = NUM_WHOLE; i < NUM_GROUPS; i++)
    whole.d[i] = 0;
  whole.scale = 0;
  memset(&part, 0, sizeof(part));
  return multiply(&whole, b, &part) < 0 ? -1 : add(a, &part, 1, out);
}
