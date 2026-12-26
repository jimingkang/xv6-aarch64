// Run the Raft rules of user/mygres/replication/raft.c through lost, late,
// repeated and reordered messages, cut networks and crashes, and check after
// every step what Raft promises:
//   - a term has at most one leader
//   - what was committed once is the same on every node, for ever
//   - a write that was confirmed to the client is never lost
// and at the end, with the network whole again, that all logs become equal
// within a minute.
//   raftsim [RUNS [NODES [FIRST_SEED]]]      see run.sh
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "user/mygres/raft.h"

enum { MAXLOG = 6000, QUEUE = 4096, BATCH = 4, STEP = 1000, ELECTION = 150000 };
enum { VOTE_REQ = 1, VOTE_REPLY, APPEND, APPEND_REPLY };

struct entry { uint64 lsn; uint32 length, term, prev_term, pad; uint64 value; };

struct node {
  struct raft r;
  int up;
  struct entry log[MAXLOG];       // kept on disk, like term and vote
  int nlog;
  uint64 end;
  uint64 base;                    // commit that a restart still knows: a checkpoint
  int verified;                   // entries compared with truth[]
  uint64 back;                    // down until then
};

struct msg {
  int used, type, from, to;
  uint64 at, term, a, b;
  uint32 x, y;
  int n;
  struct entry e[BATCH];
};

static struct node nodes[RAFT_MAX_NODES];
static struct msg queue[QUEUE];
static struct entry truth[MAXLOG];
static int ntruth, nnodes, cut[RAFT_MAX_NODES][RAFT_MAX_NODES], calm;
static uint64 now, rng, seed, leader_of[100000], next_value = 1;
static struct { uint64 value, term, end; int node; } pending[MAXLOG];
static int npending, nacked;
static uint64 acked[MAXLOG];

static uint64
rnd(uint64 n)
{
  rng ^= rng << 13; rng ^= rng >> 7; rng ^= rng << 17;
  return rng % n;
}

static void
die(const char *what, int node)
{
  printf("FAIL seed=%lu nodes=%d time=%lu ms node=%d: %s\n", (unsigned long)seed, nnodes,
         (unsigned long)(now / 1000), node, what);
  for(int i = 0; i < nnodes; i++){
    struct node *n = &nodes[i];
    printf("  node %d %s role=%d term=%lu commit=%lu end=%lu entries=%d\n", i,
           n->up ? "up" : "down", n->r.role, (unsigned long)n->r.term,
           (unsigned long)n->r.commit, (unsigned long)n->end, n->nlog);
  }
  exit(1);
}

static uint32
last_term(struct node *n)
{
  return n->nlog ? n->log[n->nlog - 1].term : 0;
}

static int
find(struct node *n, uint64 lsn)
{
  for(int i = n->nlog - 1; i >= 0 && n->log[i].lsn >= lsn; i--)
    if(n->log[i].lsn == lsn)
      return i;
  return -1;
}

static void
add(struct node *n, uint32 length, uint32 term, uint64 value)
{
  if(n->nlog == MAXLOG)
    die("log full", (int)(n - nodes));
  n->log[n->nlog] = (struct entry){ n->end, length, term, last_term(n), 0, value };
  n->nlog++;
  n->end += length;
}

// Everything below a node's commit must be what was committed first.
static void
verify(struct node *n)
{
  if(n->r.commit > n->end)
    die("commit beyond the end of the log", (int)(n - nodes));
  while(n->verified < n->nlog &&
        n->log[n->verified].lsn + n->log[n->verified].length <= n->r.commit){
    struct entry *e = &n->log[n->verified];
    if(n->verified == ntruth)
      truth[ntruth++] = *e;
    else if(memcmp(e, &truth[n->verified], sizeof(*e)) != 0)
      die("a committed record differs between nodes", (int)(n - nodes));
    n->verified++;
  }
}

static void
send(struct msg *m)
{
  if(!calm && rnd(100) < 8)
    return;                       // lost
  for(int copies = !calm && rnd(100) < 5 ? 2 : 1; copies > 0; copies--)
    for(int i = 0; i < QUEUE; i++)
      if(!queue[i].used){
        queue[i] = *m;
        queue[i].used = 1;
        queue[i].at = now + STEP * (1 + rnd(calm || rnd(10) ? 20 : 400));
        break;
      }
}

static void
lead(struct node *n)
{
  int id = n - nodes;
  if(n->r.term >= 100000)
    die("too many terms", id);
  if(leader_of[n->r.term])
    die("two leaders in one term", id);
  leader_of[n->r.term] = id + 1;
  raft_lead(&n->r, n->end, last_term(n), now);
  add(n, 16 * (1 + rnd(3)), n->r.term, 0);    // the record that opens the term
  if(raft_advance(&n->r, n->end))
    verify(n);
}

static void
deliver(struct msg *m)
{
  struct node *n = &nodes[m->to];
  struct raft *r = &n->r;
  struct msg a = { .from = m->to, .to = m->from };
  int out;
  switch(m->type){
  case VOTE_REQ:
    out = raft_vote_request(r, m->from, m->term, m->y, m->a, m->x, n->end,
                            last_term(n), now);
    a.type = VOTE_REPLY;
    a.x = (out & RAFT_GRANT) != 0;
    a.y = m->y;
    a.term = a.x ? m->term : r->term;
    send(&a);
    break;
  case VOTE_REPLY:
    out = raft_vote_reply(r, m->from, m->term, m->y, m->x, now);
    if(out & RAFT_LEAD)
      lead(n);
    break;
  case APPEND: {
    struct raft_entry e[BATCH];
    uint32 mine[BATCH];
    uint skip;
    int at = find(n, m->a);
    int prev_ok = m->a == n->end ? m->x == last_term(n) :
                  at >= 0 && n->log[at].prev_term == m->x;
    uint64 cutat, end = m->a;
    out = raft_append(r, m->from, m->term, now);
    a.type = APPEND_REPLY;
    a.term = r->term;
    a.a = n->end;
    a.y = last_term(n);
    for(int i = 0; i < m->n; i++){
      at = find(n, m->e[i].lsn);
      mine[i] = at < 0 ? RAFT_NO_TERM : n->log[at].term;
      e[i] = (struct raft_entry){ m->e[i].lsn, m->e[i].length, m->e[i].term };
      end += m->e[i].length;
    }
    if((out & RAFT_OK) &&
       raft_match(r, m->a, prev_ok, e, m->n, n->end, mine, &skip, &cutat) == 0){
      if(cutat < n->end){
        if(cutat < r->commit)
          die("a committed record would be cut off", m->to);
        int i = find(n, cutat);
        if(i < 0)
          die("cut at a place where no record starts", m->to);
        n->nlog = i;
        n->end = cutat;
        if(n->verified > i)
          die("a verified record was cut off", m->to);
      }
      for(int i = skip; i < m->n; i++){
        if(m->e[i].lsn != n->end || m->e[i].prev_term != last_term(n))
          die("gap in the log", m->to);
        add(n, m->e[i].length, m->e[i].term, m->e[i].value);
      }
      if(raft_follower_commit(r, m->b, end))
        verify(n);
      a.x = 1;
      a.a = end;
    }
    send(&a);
    break;
  }
  case APPEND_REPLY:
    out = raft_append_reply(r, m->from, m->term, m->x, m->a, m->y, n->end, now);
    if(out & RAFT_COMMIT)
      verify(n);
    break;
  }
}

// What the sending side of a node does when it wakes up.
static void
talk(struct node *n)
{
  struct raft *r = &n->r;
  for(int p = 0; p < nnodes; p++){
    struct msg m = { .from = r->self, .to = p };
    if(p == (int)r->self)
      continue;
    if(r->role == RAFT_CANDIDATE && !(r->asked & 1U << p)){
      r->asked |= 1U << p;
      m.type = VOTE_REQ;
      m.term = r->term + r->prevote;
      m.y = r->prevote;
      m.a = n->end;
      m.x = last_term(n);
      send(&m);
    } else if(raft_send_due(r, p, n->end, now)){
      if(r->probe[p]){            // refused: where does its log leave ours?
        int i = find(n, r->probe_end[p]);
        uint64 limit = r->probe_end[p] < r->next[p] ? r->probe_end[p] : r->next[p] - 1;
        if(r->probe_end[p] == n->end && r->probe_term[p] == last_term(n))
          raft_reposition(r, p, n->end, last_term(n));
        else if(i >= 0 && n->log[i].prev_term == r->probe_term[p])
          raft_reposition(r, p, n->log[i].lsn, n->log[i].prev_term);
        else {
          if(limit == r->probe_end[p] && limit > 0)
            limit--;
          for(i = n->nlog - 1; i > 0 && n->log[i].lsn > limit; i--)
            ;
          raft_reposition(r, p, n->log[i].lsn, n->log[i].prev_term);
        }
      }
      int i = r->next[p] == n->end ? n->nlog : find(n, r->next[p]);
      uint64 end = r->next[p];
      uint32 end_term = r->next_term[p];
      if(i < 0)
        die("next[] is not the start of a record", r->self);
      m.type = APPEND;
      m.term = r->term;
      m.a = r->next[p];
      m.x = r->next_term[p];
      m.b = r->commit;
      for(int max = 1 + rnd(BATCH); m.n < max && i < n->nlog; i++){
        m.e[m.n++] = n->log[i];
        end += n->log[i].length;
        end_term = n->log[i].term;
      }
      raft_sent(r, p, end, end_term, now);
      send(&m);
    }
  }
}

static void
restart(struct node *n)
{
  uint64 term = n->r.term;
  int vote = n->r.voted_for;
  raft_init(&n->r, n - nodes, nnodes, term, vote, n->base, now, ELECTION, seed);
  n->up = 1;
  n->verified = 0;
  verify(n);
}

static void
faults(void)
{
  if(rnd(2500) == 0){             // a node dies, with all it had in memory
    struct node *n = &nodes[rnd(nnodes)];
    if(n->up){
      n->up = 0;
      n->back = now + STEP * (100 + rnd(2000));
    }
  }
  if(rnd(1500) == 0){             // the network breaks somewhere, or heals
    int kind = rnd(4), who = rnd(nnodes);
    memset(cut, 0, sizeof(cut));
    for(int i = 0; i < nnodes; i++)
      for(int j = 0; j < nnodes; j++)
        if(kind == 1)             // one node alone
          cut[i][j] = (i == who) != (j == who);
        else if(kind == 2)        // one direction of one node
          cut[i][j] = i == who && j != who;
        else if(kind == 3)        // two groups
          cut[i][j] = (i <= who) != (j <= who);
  }
  if(rnd(700) == 0){              // a checkpoint
    struct node *n = &nodes[rnd(nnodes)];
    if(n->up)
      n->base = n->r.commit;
  }
}

static void
client(void)
{
  struct node *n = &nodes[rnd(nnodes)];
  struct raft *r = &n->r;
  if(rnd(4) == 0 && n->up && r->role == RAFT_LEADER && r->commit > r->term_start &&
     npending < MAXLOG && n->nlog < MAXLOG - 100){
    pending[npending].value = next_value;
    pending[npending].term = r->term;
    pending[npending].node = r->self;
    add(n, 16 * (1 + rnd(8)), r->term, next_value++);
    pending[npending++].end = n->end;
    if(raft_advance(r, n->end))
      verify(n);
  }
  for(int i = 0; i < npending; i++){
    n = &nodes[pending[i].node];
    if(n->up && n->r.role == RAFT_LEADER && n->r.term == pending[i].term &&
       n->r.commit >= pending[i].end){
      acked[nacked++] = pending[i].value;   // the client hears "committed"
      pending[i--] = pending[--npending];
    }
  }
}

// Every node has the whole log, knows that it is committed, and one leads.
static int
settled(void)
{
  int leaders = 0;
  for(int i = 0; i < nnodes; i++){
    struct node *n = &nodes[i];
    leaders += n->r.role == RAFT_LEADER;
    if(n->end != nodes[0].end || n->r.commit != n->end)
      return 0;
  }
  return leaders == 1;
}

static int
run(void)
{
  rng = seed * 0x9e3779b97f4a7c15UL + 1;
  now = 0;
  ntruth = npending = nacked = calm = 0;
  memset(nodes, 0, sizeof(nodes));
  memset(queue, 0, sizeof(queue));
  memset(cut, 0, sizeof(cut));
  memset(leader_of, 0, sizeof(leader_of));
  for(int i = 0; i < nnodes; i++)
    restart(&nodes[i]);
  for(uint64 end = 20000000; now < end + 60000000; now += STEP){
    if(now > end + 3000000 && now % (50 * STEP) == 0 && settled())
      break;
    if(now == end){               // all well again: the logs must become equal
      calm = 1;
      memset(cut, 0, sizeof(cut));
      for(int i = 0; i < nnodes; i++)
        nodes[i].back = now;
    }
    if(!calm)
      faults();
    for(int i = 0; i < nnodes; i++)
      if(!nodes[i].up && now >= nodes[i].back)
        restart(&nodes[i]);
    for(int i = 0; i < QUEUE; i++)
      if(queue[i].used && queue[i].at <= now){
        struct msg m = queue[i];
        queue[i].used = 0;
        if(nodes[m.to].up && !cut[m.from][m.to])
          deliver(&m);
      }
    for(int i = 0; i < nnodes; i++){
      struct node *n = &nodes[i];
      if(!n->up)
        continue;
      if(now % (10 * STEP) == 0 && (raft_tick(&n->r, now) & RAFT_LEAD))
        lead(n);
      talk(n);
    }
    if(now < end + 3000000)
      client();
  }
  int leaders = 0;
  for(int i = 0; i < nnodes; i++){
    struct node *n = &nodes[i];
    leaders += n->r.role == RAFT_LEADER;
    if(n->nlog != nodes[0].nlog || n->r.commit != n->end ||
       memcmp(n->log, nodes[0].log, n->nlog * sizeof(n->log[0])) != 0)
      die("the logs did not become equal", i);
  }
  if(leaders != 1)
    die("not exactly one leader at the end", -1);
  for(int i = 0; i < nacked; i++){
    int found = 0;
    for(int j = 0; j < ntruth && !found; j++)
      found = truth[j].value == acked[i];
    if(!found)
      die("a confirmed write is lost", -1);
  }
  return nacked;
}

int
main(int argc, char **argv)
{
  int runs = argc > 1 ? atoi(argv[1]) : 200;
  uint64 first = argc > 3 ? atol(argv[3]) : 1, writes = 0, terms = 0;
  nnodes = argc > 2 ? atoi(argv[2]) : 3;
  for(seed = first; seed < first + runs; seed++){
    writes += run();
    for(int i = 0; i < nnodes; i++)
      if(nodes[i].r.term > terms)
        terms = nodes[i].r.term;
  }
  printf("raftsim nodes=%d runs=%d confirmed-writes=%lu highest-term=%lu ok\n", nnodes,
         runs, (unsigned long)writes, (unsigned long)terms);
  return 0;
}
