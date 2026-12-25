#include "user/mygres/mygres.h"
#include "user/mygres/nodes.h"

// Dates and times in ISO form, years 1 to 9999.  A date is a number of days since
// 2000-01-01, a timestamp of microseconds, both as in PostgreSQL.  The time zone is
// always UTC.

#define EPOCH 730425              /* days from 0000-03-01 to 2000-01-01 */

// With years starting in March the leap day is the last day of a year.
static int
date_to_days(int y, int m, int d)
{
  y -= m <= 2;
  return 365 * y + y / 4 - y / 100 + y / 400 + (153 * ((m + 9) % 12) + 2) / 5 +
         d - 1 - EPOCH;
}

static void
days_to_date(int days, int *y, int *m, int *d)
{
  days += EPOCH;
  int era = days / 146097, day = days % 146097;           // of 400 years
  int year = (day - day / 1460 + day / 36524 - day / 146096) / 365;
  day -= 365 * year + year / 4 - year / 100;
  int month = (5 * day + 2) / 153;
  *d = day - (153 * month + 2) / 5 + 1;
  *m = month < 10 ? month + 3 : month - 9;
  *y = era * 400 + year + (*m <= 2);
}

static int
days_in_month(int y, int m)
{
  if(m == 2)
    return y % 4 == 0 && (y % 100 || y % 400 == 0) ? 29 : 28;
  return m == 4 || m == 6 || m == 9 || m == 11 ? 30 : 31;
}

struct reader {
  char *p, *end;
};

static int
read_number(struct reader *r, uint most, int *out)
{
  uint n = 0;
  for(*out = 0; r->p < r->end && n < most && *r->p >= '0' && *r->p <= '9'; n++)
    *out = *out * 10 + *r->p++ - '0';
  return n;
}

static int
skip(struct reader *r, char c)
{
  if(r->p == r->end || *r->p != c)
    return 0;
  r->p++;
  return 1;
}

// hours:minutes[:seconds[.fraction]] in microseconds.
static int
read_time(struct reader *r, int64 *out)
{
  int h, m, s = 0, fraction = 0;
  if(!read_number(r, 2, &h) || !skip(r, ':') || read_number(r, 2, &m) != 2)
    return -1;
  if(skip(r, ':')){
    if(read_number(r, 2, &s) != 2)
      return -1;
    if(skip(r, '.')){
      uint n = read_number(r, 6, &fraction);
      if(n == 0)
        return -1;
      for(; n < 6; n++)
        fraction *= 10;
      if(r->p < r->end && *r->p >= '5' && *r->p <= '9')
        fraction++;
      while(r->p < r->end && *r->p >= '0' && *r->p <= '9')
        r->p++;
    }
  }
  *out = ((h * 60L + m) * 60 + s) * 1000000 + fraction;
  return h > 24 || m > 59 || s > 60 || *out > DAY_US ? -2 : 0;
}

// Z, UTC, +08, +0800 or +08:00 in seconds; it may be missing.
static int
read_zone(struct reader *r, int *out)
{
  int h, m = 0;
  *out = 0;
  while(skip(r, ' '))
    ;
  if(skip(r, 'Z') || skip(r, 'z'))
    return 0;
  if(r->end - r->p >= 3 && memcmp(r->p, "UTC", 3) == 0){
    r->p += 3;
    return 0;
  }
  int minus = skip(r, '-');
  if(!minus && !skip(r, '+'))
    return 0;
  if(read_number(r, 2, &h) != 2)
    return -1;
  if(skip(r, ':') ? read_number(r, 2, &m) != 2 : read_number(r, 2, &m) == 1)
    return -1;
  *out = (h * 60 + m) * 60 * (minus ? -1 : 1);
  return h > 15 || m > 59 ? -2 : 0;
}

// 0 ok, -1 not a date or time, -2 out of range.
int
datetime_parse(char *text, uint n, uint32 type, int64 *out)
{
  struct reader r = { text, text + n };
  int y, m, d, zone = 0;
  int64 us = 0;
  while(r.p < r.end && *r.p == ' ')
    r.p++;
  while(r.end > r.p && r.end[-1] == ' ')
    r.end--;
  if(type == TYPE_TIME){
    int e = read_time(&r, out);
    return e ? e : r.p == r.end ? 0 : -1;
  }
  if(read_number(&r, 4, &y) != 4 || !skip(&r, '-') || !read_number(&r, 2, &m) ||
     !skip(&r, '-') || !read_number(&r, 2, &d))
    return -1;
  if(r.p < r.end && (skip(&r, ' ') || skip(&r, 'T') || skip(&r, 't'))){
    while(skip(&r, ' '))
      ;
    int e = read_time(&r, &us);
    if(e == 0)
      e = read_zone(&r, &zone);
    if(e)
      return e;
  }
  if(r.p != r.end)
    return -1;
  if(y < 1 || m < 1 || m > 12 || d < 1 || d > days_in_month(y, m))
    return -2;
  *out = date_to_days(y, m, d);
  if(type != TYPE_DATE)
    *out = *out * DAY_US + us;
  if(type == TYPE_TIMESTAMPTZ)    // a timestamp ignores the zone
    *out -= zone * 1000000L;
  return 0;
}

static char *
put_number(char *p, int n, int width)
{
  for(int i = width; i-- > 0; n /= 10)
    p[i] = '0' + n % 10;
  return p + width;
}

// Returns the length, at most 32.
uint
datetime_format(int64 v, uint32 type, char *out)
{
  char *p = out;
  int64 days = type == TYPE_DATE ? v : v / DAY_US, us = v % DAY_US;
  if(type != TYPE_DATE && us < 0){
    days--;
    us += DAY_US;
  }
  if(type == TYPE_TIME){
    days = 0;
    us = v;
  } else {
    int y, m, d;
    days_to_date(days, &y, &m, &d);
    p = put_number(p, y, 4);
    *p++ = '-';
    p = put_number(p, m, 2);
    *p++ = '-';
    p = put_number(p, d, 2);
    if(type == TYPE_DATE)
      return p - out;
    *p++ = ' ';
  }
  int seconds = us / 1000000, fraction = us % 1000000;
  p = put_number(p, seconds / 3600, 2);
  *p++ = ':';
  p = put_number(p, seconds / 60 % 60, 2);
  *p++ = ':';
  p = put_number(p, seconds % 60, 2);
  if(fraction){
    *p++ = '.';
    p = put_number(p, fraction, 6);
    while(p[-1] == '0')
      p--;
  }
  if(type == TYPE_TIMESTAMPTZ){
    *p++ = '+';
    *p++ = '0';
    *p++ = '0';
  }
  return p - out;
}
