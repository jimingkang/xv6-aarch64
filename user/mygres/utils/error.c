#include <stdarg.h>
#include "user/mygres/mygres.h"

struct error last_error;

static uint
format_list(char *out, uint size, char *format, va_list ap)
{
  uint n = 0;
#define PUT(c) do { if(n + 1 < size) out[n++] = (c); } while(0)
  for(; *format; format++){
    if(*format != '%'){
      PUT(*format);
      continue;
    }
    switch(*++format){
    case 's':
      for(char *s = va_arg(ap, char *); *s; s++)
        PUT(*s);
      break;
    case 'd':
    case 'l': {
      char digits[24];
      int i = 0;
      long value = *format == 'd' ? va_arg(ap, int) : va_arg(ap, long);
      uint64 rest = value < 0 ? -(uint64)value : (uint64)value;
      do
        digits[i++] = '0' + rest % 10;
      while(rest /= 10);
      if(value < 0)
        PUT('-');
      while(i > 0)
        PUT(digits[--i]);
      break;
    }
    default:
      PUT(*format);
    }
  }
#undef PUT
  out[n] = 0;
  return n;
}

// %s, %d (int) and %l (long).  Cuts off what does not fit; returns the length.
uint
format_text(char *out, uint size, char *format, ...)
{
  va_list ap;
  va_start(ap, format);
  uint n = format_list(out, size, format, ap);
  va_end(ap);
  return n;
}

// Describe an error for the client.  Always returns -1.
int
fail(char *code, char *format, ...)
{
  va_list ap;
  strcpy(last_error.code, code);
  va_start(ap, format);
  format_list(last_error.message, sizeof(last_error.message), format, ap);
  va_end(ap);
  return -1;
}
