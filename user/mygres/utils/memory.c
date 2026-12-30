#include "user/mygres/mygres.h"

// Memory for one statement, like a PostgreSQL memory context: palloc() as you
// go, preset() frees everything at once.  One small chunk is kept for reuse.

#define CHUNK 16000U

struct chunk {
  struct chunk *next;
  uint size, used;
};

static struct chunk *chunks;

// Returns zeroed memory, or 0 after fail().
void *
palloc(uint size)
{
  size = (size + 15) & ~15U;
  if(chunks == 0 || chunks->size - chunks->used < size){
    uint want = size > CHUNK ? size : CHUNK;
    struct chunk *c = malloc(sizeof(*c) + 16 + want);
    if(c == 0){
      fail("53200", "out of memory");
      return 0;
    }
    c->next = chunks;
    c->size = want;
    c->used = 0;
    chunks = c;
  }
  char *base = (char *)(((uint64)(chunks + 1) + 15) & ~15UL);
  void *p = base + chunks->used;
  chunks->used += size;
  memset(p, 0, size);
  return p;
}

void
preset(void)
{
  struct chunk *keep = 0;
  while(chunks){
    struct chunk *next = chunks->next;
    if(keep == 0 && chunks->size == CHUNK)
      keep = chunks;
    else
      free(chunks);
    chunks = next;
  }
  if(keep){
    keep->next = 0;
    keep->used = 0;
  }
  chunks = keep;
}

// Remember how much memory is in use now, and later give back everything that
// was taken since then.  For work that is repeated many times in one statement.
void
pmark(struct palloc_mark *mark)
{
  mark->chunk = chunks;
  mark->used = chunks ? chunks->used : 0;
}

void
prelease(struct palloc_mark *mark)
{
  while(chunks != mark->chunk){
    struct chunk *next = chunks->next;
    free(chunks);
    chunks = next;
  }
  if(chunks)
    chunks->used = mark->used;
}

uint32
hash_bytes(void *data, uint n)
{
  uchar *p = data;
  uint32 h = 2166136261U;
  for(uint i = 0; i < n; i++){
    h ^= p[i];
    h *= 16777619U;
  }
  return h;
}

uint64
roundup_page(uint64 n)
{
  return (n + PAGE_SIZE - 1) & ~(uint64)(PAGE_SIZE - 1);
}

// A signed decimal number, blanks around it allowed.  0 ok, -1 not a number,
// -2 out of range.
int
parse_int(char *text, uint length, int64 *out)
{
  char *end = text + length;
  while(text < end && (*text == ' ' || *text == '\t' || *text == '\n'))
    text++;
  while(end > text && (end[-1] == ' ' || end[-1] == '\t' || end[-1] == '\n'))
    end--;
  int negative = text < end && *text == '-';
  if(text < end && (*text == '-' || *text == '+'))
    text++;
  if(text == end)
    return -1;
  int64 n = 0;
  int overflow = 0;
  for(; text < end; text++){
    if(*text < '0' || *text > '9')
      return -1;
    int digit = *text - '0';
    // Accumulate downwards: the smallest number has no positive counterpart.
    if(n < (-0x7fffffffffffffffL - 1 + digit) / 10)
      overflow = 1;
    else
      n = n * 10 - digit;
  }
  if(overflow || (!negative && n == -0x7fffffffffffffffL - 1))
    return -2;
  *out = negative ? n : -n;
  return 0;
}
