#include "user/mygres/libpq/libpq.h"
#include <uapi/poll.h>

#define FLUSH_AT 8192U

static int connection;
static int broken;
static int (*watch)(void);
static uchar *input, *output;
static uint input_size, output_size;
static uint output_used, message_start;
static uint flushes, held_at, held_flushes;

void
pq_init(int fd)
{
  connection = fd;
}

// Whoever is at the other end may disappear without a word; then read() would
// wait for ever.  With this, the session ends once alive() says no.
void
pq_watch(int (*alive)(void))
{
  watch = alive;
}

// Wait until there is something to read, or the connection is over: > 0.
// 0: not within ms milliseconds.
int
socket_wait(int fd, int ms)
{
  struct pollfd p;
  memset(&p, 0, sizeof(p));
  p.fd = fd;
  p.events = POLLIN;
  return poll(&p, 1, ms);
}

static int
read_all(void *buffer, uint n)
{
  uint done = 0;
  while(done < n){
    while(watch && socket_wait(connection, 500) == 0)
      if(!watch())
        return -1;
    int r = read(connection, (char *)buffer + done, n - done);
    if(r <= 0)
      return -1;
    done += r;
  }
  return 0;
}

static int
grow(uchar **buffer, uint *size, uint used, uint need)
{
  if(need <= *size)
    return 0;
  uint bigger = *size ? *size : 2 * FLUSH_AT;
  while(bigger < need)
    bigger *= 2;
  uchar *new = malloc(bigger);
  if(new == 0)
    return -1;
  if(*buffer){
    memmove(new, *buffer, used);
    free(*buffer);
  }
  *buffer = new;
  *size = bigger;
  return 0;
}

// The rest of a message, after its length was read.  A zero byte is added.
static int
read_body(uint32 length, uchar **body, uint *body_length)
{
  length = pq_get32((uchar *)&length);
  if(length < 4 || length > PQ_MAX_MESSAGE ||
     grow(&input, &input_size, 0, length) < 0 || read_all(input, length - 4) < 0)
    return -1;
  input[length - 4] = 0;
  *body = input;
  *body_length = length - 4;
  return 0;
}

int
pq_startup_packet(uchar **body, uint *length)
{
  uint32 n;
  return read_all(&n, 4) < 0 ? -1 : read_body(n, body, length);
}

int
pq_message(char *type, uchar **body, uint *length)
{
  uchar header[5];
  uint32 n;
  if(read_all(header, 5) < 0)
    return -1;
  *type = header[0];
  memmove(&n, header + 1, 4);
  return read_body(n, body, length);
}

int
pq_flush(void)
{
  uint done = 0;
  while(!broken && done < output_used){
    int n = write(connection, output + done, output_used - done);
    if(n <= 0)
      broken = 1;
    else
      done += n;
  }
  output_used = 0;
  flushes++;
  return broken ? -1 : 0;
}

// Remember where the output is, so that pq_drop() can take back what comes
// after this.  -1: it cannot, a part has been sent.
void
pq_hold(void)
{
  held_at = output_used;
  held_flushes = flushes;
}

int
pq_drop(void)
{
  if(held_flushes != flushes || output_used < held_at)
    return -1;
  output_used = held_at;
  return 0;
}

int
pq_write_byte(char c)
{
  pq_put_bytes(&c, 1);
  return pq_flush();
}

void
pq_begin(char type)
{
  uint32 length = 0;
  pq_put_bytes(&type, 1);
  message_start = output_used;
  pq_put_bytes(&length, 4);
}

void
pq_put_bytes(void *data, uint n)
{
  if(broken || grow(&output, &output_size, output_used, output_used + n) < 0){
    broken = 1;
    return;
  }
  memmove(output + output_used, data, n);
  output_used += n;
}

void
pq_put16(uint value)
{
  uchar b[2] = { value >> 8, value };
  pq_put_bytes(b, 2);
}

void
pq_put32(uint32 value)
{
  uchar b[4] = { value >> 24, value >> 16, value >> 8, value };
  pq_put_bytes(b, 4);
}

void
pq_put64(uint64 value)
{
  pq_put32(value >> 32);
  pq_put32(value);
}

void
pq_put_string(char *s)
{
  pq_put_bytes(s, strlen(s) + 1);
}

void
pq_end(void)
{
  if(broken)
    return;
  uint length = output_used - message_start;
  for(uint i = 0; i < 4; i++)
    output[message_start + i] = length >> (24 - 8 * i);
  if(output_used >= FLUSH_AT)
    pq_flush();
}

void
pq_put_message(char type, void *body, uint n)
{
  pq_begin(type);
  pq_put_bytes(body, n);
  pq_end();
}

void
pq_error(char *severity, struct error *e)
{
  pq_begin('E');
  pq_put_bytes("S", 1);
  pq_put_string(severity);
  pq_put_bytes("V", 1);
  pq_put_string(severity);
  pq_put_bytes("C", 1);
  pq_put_string(e->code);
  pq_put_bytes("M", 1);
  pq_put_string(e->message);
  pq_put_bytes("", 1);
  pq_end();
}

uint
pq_get16(uchar *p)
{
  return p[0] << 8 | p[1];
}

uint32
pq_get32(uchar *p)
{
  return (uint32)p[0] << 24 | p[1] << 16 | p[2] << 8 | p[3];
}

// A zero-terminated string inside a message, or 0.
char *
pq_get_string(uchar **p, uchar *end)
{
  char *s = (char *)*p;
  while(*p < end && **p)
    (*p)++;
  if(*p >= end)
    return 0;
  (*p)++;
  return s;
}
