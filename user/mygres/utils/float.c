#include "user/mygres/mygres.h"
#include "user/mygres/nodes.h"

// Floating point numbers to text and back, both exact: the text is the shortest
// one that gives the same number again, as in PostgreSQL.  Everything is computed
// with large integers, a number being num / den.

#define WORDS 48U                 /* 1536 bits; the largest need about 1300 */

struct big {
  uint n;                         // words in use; the last one is not 0
  uint32 w[WORDS];
};

struct format {
  int bits;                       // of the mantissa
  int least;                      // exponent of the smallest normal number
  int most;                       // of the largest
};

static struct format
format_of(uint32 type)
{
  struct format f8 = { 53, -1022, 1023 }, f4 = { 24, -126, 127 };
  return type == TYPE_FLOAT4 ? f4 : f8;
}

static void
big_set(struct big *a, uint64 n)
{
  a->w[0] = n;
  a->w[1] = n >> 32;
  a->n = a->w[1] ? 2 : a->w[0] ? 1 : 0;
}

static void
big_multiply(struct big *a, uint32 by, uint32 add)
{
  uint64 carry = add;
  for(uint i = 0; i < a->n; i++){
    carry += a->w[i] * (uint64)by;
    a->w[i] = carry;
    carry >>= 32;
  }
  if(carry && a->n < WORDS)
    a->w[a->n++] = carry;
}

static void
big_power10(struct big *a, uint n)
{
  for(; n >= 9; n -= 9)
    big_multiply(a, 1000000000U, 0);
  for(; n; n--)
    big_multiply(a, 10, 0);
}

static void
big_shift(struct big *a, uint bits)
{
  uint words = bits / 32;
  bits %= 32;
  if(a->n == 0)
    return;
  big_multiply(a, 1U << bits, 0);
  if(a->n + words > WORDS)
    words = WORDS - a->n;         // does not happen
  memmove(a->w + words, a->w, a->n * sizeof(a->w[0]));
  memset(a->w, 0, words * sizeof(a->w[0]));
  a->n += words;
}

static int
big_bits(struct big *a)
{
  return a->n ? 32 * a->n - __builtin_clz(a->w[a->n - 1]) : 0;
}

static int
big_compare(struct big *a, struct big *b)
{
  if(a->n != b->n)
    return a->n < b->n ? -1 : 1;
  for(uint i = a->n; i-- > 0; )
    if(a->w[i] != b->w[i])
      return a->w[i] < b->w[i] ? -1 : 1;
  return 0;
}

static void
big_add(struct big *a, struct big *b)
{
  uint64 carry = 0;
  uint n = a->n > b->n ? a->n : b->n;
  for(uint i = 0; i < n; i++){
    carry += (uint64)(i < a->n ? a->w[i] : 0) + (i < b->n ? b->w[i] : 0);
    a->w[i] = carry;
    carry >>= 32;
  }
  a->n = n;
  if(carry && n < WORDS)
    a->w[a->n++] = carry;
}

// a must not be smaller than b.
static void
big_subtract(struct big *a, struct big *b)
{
  int64 borrow = 0;
  for(uint i = 0; i < a->n; i++){
    borrow += (int64)a->w[i] - (i < b->n ? b->w[i] : 0);
    a->w[i] = borrow;
    borrow >>= 32;
  }
  while(a->n && a->w[a->n - 1] == 0)
    a->n--;
}

// 2 to the power of n, for a normal result.
static double
power2(int n)
{
  union { uint64 bits; double real; } u = { (uint64)(n + 1023) << 52 };
  return u.real;
}

static uint64
real_bits(double v)
{
  union { double real; uint64 bits; } u = { v };
  return u.bits;
}

// digits * 10^exponent to the nearest number.  -1 if it is out of range.
static int
from_decimal(char *digits, uint n, int exponent, struct format f, double *out)
{
  static struct big num, den;
  uint64 mantissa = 0;
  *out = 0;
  if(n == 0)
    return 0;
  if((int)n + exponent > 310 || (int)n + exponent < -330)
    return -1;
  big_set(&num, 0);
  big_set(&den, 1);
  for(uint i = 0; i < n; i++)
    if(num.n)
      big_multiply(&num, 10, digits[i]);
    else
      big_set(&num, digits[i]);
  big_power10(exponent > 0 ? &num : &den, exponent > 0 ? exponent : -exponent);
  // Bring num / den between 1 and 2; the number is that times 2^e.
  int e = big_bits(&num) - big_bits(&den);
  big_shift(e > 0 ? &den : &num, e > 0 ? e : -e);
  if(big_compare(&num, &den) < 0){
    big_shift(&num, 1);
    e--;
  }
  int bits = e < f.least ? f.bits - (f.least - e) : f.bits;
  if(bits < 0)
    return -1;
  for(int i = 0; i < bits; i++){
    int one = big_compare(&num, &den) >= 0;
    if(one)
      big_subtract(&num, &den);
    mantissa = mantissa << 1 | one;
    big_shift(&num, 1);
  }
  int half = big_compare(&num, &den);         // the rest against one half
  if(half > 0 || (half == 0 && (mantissa & 1)))
    mantissa++;
  if(mantissa == 0 || e > f.most ||
     (e == f.most && mantissa == 1UL << f.bits))
    return -1;
  e -= bits - 1;
  *out = e < -1000 ? (double)mantissa * power2(-1000) * power2(e + 1000) :
                     (double)mantissa * power2(e);
  return 0;
}

// The shortest digits of v > 0, which is 0.d1d2d3... * 10^*exponent.
static uint
to_decimal(double v, struct format f, char *digits, int *exponent)
{
  static struct big num, den, above, below, sum;
  uint64 bits = real_bits(v);
  uint64 mantissa = bits & ((1UL << 52) - 1);
  int e = bits >> 52, n = 0;
  if(e)
    mantissa |= 1UL << 52;
  else
    e = 1;
  e -= 1075;                      // v = mantissa * 2^e
  if(f.bits < 53){
    while(mantissa < 1UL << 52){  // not for a float4, but it does no harm
      mantissa <<= 1;
      e--;
    }
    int drop = 53 - f.bits;
    if(e + drop < f.least - f.bits + 1)
      drop = f.least - f.bits + 1 - e;
    mantissa >>= drop;
    e += drop;
  }
  int even = !(mantissa & 1);
  // The next number below is closer at a power of two.
  int edge = mantissa == 1UL << (f.bits - 1) && e > f.least - f.bits + 1;
  big_set(&num, mantissa);
  big_set(&den, 1);
  big_set(&below, 1);
  if(e > 0){
    big_shift(&num, e);
    big_shift(&below, e);
  } else
    big_shift(&den, -e);
  above = below;
  big_shift(&num, 1 + edge);
  big_shift(&den, 1 + edge);
  big_shift(&above, edge);

  // Any number between num - below and num + above reads as v.
  int k = (int)((e + 63 - __builtin_clzl(mantissa)) * 0.30103);
  if(k >= 0)
    big_power10(&den, k);
  else {
    big_power10(&num, -k);
    big_power10(&above, -k);
    big_power10(&below, -k);
  }
  for(;;){
    sum = num;
    big_add(&sum, &above);
    int r = big_compare(&sum, &den);
    if(r > 0 || (r == 0 && even)){
      big_multiply(&den, 10, 0);
      k++;
      continue;
    }
    big_multiply(&sum, 10, 0);
    r = big_compare(&sum, &den);
    if(r > 0 || (r == 0 && even))
      break;
    big_multiply(&num, 10, 0);
    big_multiply(&above, 10, 0);
    big_multiply(&below, 10, 0);
    k--;
  }
  *exponent = k;
  for(;;){
    int digit = 0;
    big_multiply(&num, 10, 0);
    big_multiply(&above, 10, 0);
    big_multiply(&below, 10, 0);
    while(big_compare(&num, &den) >= 0){
      big_subtract(&num, &den);
      digit++;
    }
    int r = big_compare(&num, &below);
    int low = r < 0 || (r == 0 && even);
    sum = num;
    big_add(&sum, &above);
    r = big_compare(&sum, &den);
    int high = r > 0 || (r == 0 && even);
    if(!low && !high){
      digits[n++] = digit;
      continue;
    }
    if(low && high){
      sum = num;
      big_shift(&sum, 1);
      high = big_compare(&sum, &den) >= 0;
    }
    digits[n++] = digit + high;
    return n;
  }
}

static int
word(char *p, char *end, char *word)
{
  while(p < end && *word && (*p | 0x20) == *word){
    p++;
    word++;
  }
  return p == end && *word == 0;
}

// 0 ok, -1 not a number, -2 out of range.
int
real_parse(char *text, uint size, uint32 type, double *out)
{
  char digits[40], *p = text, *end = text + size;
  uint n = 0;
  int negative = 0, exponent = 0, any = 0, point = 0;
  while(p < end && (*p == ' ' || (*p >= '\t' && *p <= '\r')))
    p++;
  while(end > p && (end[-1] == ' ' || (end[-1] >= '\t' && end[-1] <= '\r')))
    end--;
  if(p < end && (*p == '-' || *p == '+'))
    negative = *p++ == '-';
  union { uint64 bits; double real; } special = { 0x7ff0000000000000UL };
  if(word(p, end, "infinity") || word(p, end, "inf")){
    *out = negative ? -special.real : special.real;
    return 0;
  }
  if(word(p, end, "nan")){
    special.bits = 0x7ff8000000000000UL;
    *out = special.real;
    return 0;
  }
  for(; p < end; p++){
    if(*p == '.' && !point){
      point = 1;
      continue;
    }
    if(*p < '0' || *p > '9')
      break;
    any = 1;
    if(n < sizeof(digits)){
      if(n || *p != '0')
        digits[n++] = *p - '0';
      exponent -= point;
    } else {
      if(*p != '0')               // only matters exactly between two numbers
        digits[n - 1] |= 1;
      exponent += !point;
    }
  }
  if(!any)
    return -1;
  if(p < end && (*p == 'e' || *p == 'E')){
    int minus = 0, e = 0;
    if(++p < end && (*p == '-' || *p == '+'))
      minus = *p++ == '-';
    if(p == end)
      return -1;
    for(; p < end && *p >= '0' && *p <= '9'; p++)
      if(e < 100000)
        e = e * 10 + *p - '0';
    exponent += minus ? -e : e;
  }
  if(p != end)
    return -1;
  while(n && digits[n - 1] == 0){
    n--;
    exponent++;
  }
  int r = from_decimal(digits, n, exponent, format_of(type), out);
  if(negative)
    *out = -*out;
  return r < 0 ? -2 : 0;
}

// At most the given number of digits; 0: as many as it takes.  Returns the length,
// at most 32.
uint
real_format_digits(double v, uint32 type, uint limit, char *out)
{
  char digits[24], *p = out;
  int e;
  if(v != v){
    memmove(out, "NaN", 3);
    return 3;
  }
  if(real_bits(v) >> 63){
    *p++ = '-';
    v = -v;
  }
  if(v == 0){
    *p++ = '0';
    return p - out;
  }
  if(real_bits(v) >> 52 == 2047){
    memmove(p, "Infinity", 8);
    return p + 8 - out;
  }
  uint n = to_decimal(v, format_of(type), digits, &e);
  if(limit && n > limit){
    int up = digits[limit] >= 5;
    for(n = limit; n && up; ){
      up = ++digits[n - 1] == 10;
      if(up)
        n--;                      // a zero at the end
    }
    if(n == 0){
      digits[n++] = 1;
      e++;
    }
  }
  while(n > 1 && digits[n - 1] == 0)
    n--;
  if(e < -3 || e > (type == TYPE_FLOAT4 ? 6 : 15)){
    *p++ = '0' + digits[0];
    if(n > 1)
      *p++ = '.';
    for(uint i = 1; i < n; i++)
      *p++ = '0' + digits[i];
    *p++ = 'e';
    *p++ = --e < 0 ? '-' : '+';
    e = e < 0 ? -e : e;
    if(e >= 100)
      *p++ = '0' + e / 100;
    *p++ = '0' + e / 10 % 10;
    *p++ = '0' + e % 10;
    return p - out;
  }
  if(e <= 0){
    *p++ = '0';
    *p++ = '.';
    for(int i = e; i < 0; i++)
      *p++ = '0';
  }
  for(int i = 0; i < (int)n || i < e; i++){
    if(i == e && e > 0)
      *p++ = '.';
    *p++ = i < (int)n ? '0' + digits[i] : '0';
  }
  return p - out;
}

uint
real_format(double v, uint32 type, char *out)
{
  return real_format_digits(v, type, 0, out);
}
