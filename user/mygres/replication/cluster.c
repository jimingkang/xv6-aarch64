#include "user/mygres/libpq/libpq.h"

// The same log on several machines.
//
// With a file DB_DIR/cluster ('mygres cluster ...') the server is one node of a
// cluster.  One node is the primary: it alone takes changes, and its COMMIT
// returns once the record is on the card of a majority of the nodes.  The others
// are standbys: they get the records of the log from the primary, write them to
// their own log, answer, and put into their pages what the primary says is
// committed.  They answer queries from that.  If the primary is gone, the
// standbys elect one of them.  The rules for all this are Raft's, in raft.c;
// this file moves the messages and the records.
//
//   next_lsn      the log below this is in pages[]
//   flushed_lsn   the log on the card of this node ends here
//   raft.commit   the log below this is on a majority, and will never change
//
// A standby has next_lsn <= commit <= flushed_lsn.  A primary puts a record into
// its pages when it queues it, as without a cluster, so commit <= next_lsn; if
// it stops being the primary before a record got its majority, the pages are
// thrown away and read again from main.db and the log (run_recovery()).
//
// Processes.  The postmaster starts cluster_main(), which starts
//   ticker    the clock of Raft: elections, heartbeats, links that went silent
//   acceptor  takes connections of the nodes with a higher number
//   dialer    one for each node with a lower number: connects to it
// and each connection gets a link process with two children,
//   reader    blocks in read() and acts on what arrives
//   writer    sleeps on the link's semaphore and sends what is due
// because nothing in xv6 waits for a socket and a semaphore at once.  A process
// that hangs in read() or write() on a dead connection is killed by the ticker;
// `blocked` makes sure that this never hits one that holds the lock.

#define IO_BUSY      0U
#define IO_BLOCKED   1U           /* in read() or write(): holds nothing */
#define IO_KILLED    2U

#define MSG_HELLO        1
#define MSG_VOTE         2        /* term, y prevote, a end of log, x its term */
#define MSG_VOTE_REPLY   3        /* term, y prevote, x granted */
#define MSG_APPEND       4        /* term, a where the records start, x term of */
                                  /* the record before, b commit, c everywhere, */
                                  /* z the primary knows all that is committed */
#define MSG_APPEND_REPLY 5        /* term, x ok, a end, y its term */
#define MSG_PING         6        /* term, or 0 while it is not on the card */
#define MSG_SQL          7        /* not a link: a session, see tcop/gateway.c */

#define LINK_SILENT  (3UL * RAFT_ELECTION_US)   /* then the link is dead */
#define PING_US      (RAFT_ELECTION_US / 5)
#define TICK_US      (RAFT_ELECTION_US / 20)
#define MAX_BATCH    256U         /* records in a message */

struct net_msg {
  uint32 magic;
  uint16 type;
  uint16 from;
  uint32 length;                  // of the records that follow
  uint32 x;
  uint64 term;
  uint64 a, b, c;
  uint32 y, z;
};

struct raft_file {                // RAFT_PATH: one sector
  uint32 magic;
  uint32 checksum;
  uint64 term;
  uint64 floor;
  int voted_for;
  uchar pad[512 - 28];
};

static uchar link_in[2 * sizeof(struct wal_record)];
static uchar link_out[2 * sizeof(struct wal_record)];
static struct wal_record link_record;
static struct raft_file raft_sector;

// ---- the two files ----

// addresses: HOST:PORT for each node.  The port of the own node is where it
// listens; the others are where it finds them.
int
cluster_configure(uint self, uint nnodes, char **addresses)
{
  struct cluster_file f;
  memset(&f, 0, sizeof(f));
  if(nnodes == 0 || nnodes > MAX_NODES || self >= nnodes)
    return -1;
  for(uint i = 0; i < nnodes; i++){
    char *a = addresses[i], *colon = strchr(a, ':');
    if(colon == 0 || colon - a > 15 || atoi(colon + 1) <= 0)
      return -1;
    memmove(f.host[i], a, colon - a);
    f.port[i] = atoi(colon + 1);
  }
  f.magic = NET_MAGIC;
  f.self = self;
  f.nnodes = nnodes;
  f.checksum = hash_bytes(&f, sizeof(f));
  int fd = open(CLUSTER_PATH, O_CREATE | O_RDWR | O_TRUNC);
  if(fd < 0)
    return -1;
  int ok = pwrite(fd, &f, sizeof(f), 0) == sizeof(f) && fsync(fd) == 0;
  close(fd);
  unlink(RAFT_PATH);              // a new cluster starts at term 0
  return ok ? 0 : -1;
}

// 0 also without a cluster file: then this is the only machine.
int
cluster_load(struct shm_state *s)
{
  struct cluster_state *c = &s->cluster;
  struct cluster_file f;
  int fd = open(CLUSTER_PATH, O_RDONLY);
  if(fd < 0)
    return 0;
  int n = pread(fd, &f, sizeof(f), 0);
  close(fd);
  uint32 sum = f.checksum;
  f.checksum = 0;
  if(n != sizeof(f) || f.magic != NET_MAGIC || sum != hash_bytes(&f, sizeof(f)) ||
     f.nnodes == 0 || f.nnodes > MAX_NODES || f.self >= f.nnodes){
    printf("mygres: %s is damaged; write it again with 'mygres cluster'\n",
           CLUSTER_PATH);
    return -1;
  }
  c->file = f;
  c->stored_vote = -1;
  fd = open(RAFT_PATH, O_RDONLY);
  if(fd >= 0){
    n = pread(fd, &raft_sector, sizeof(raft_sector), 0);
    close(fd);
    sum = raft_sector.checksum;
    raft_sector.checksum = 0;
    if(n != sizeof(raft_sector) || raft_sector.magic != NET_MAGIC ||
       sum != hash_bytes(&raft_sector, sizeof(raft_sector))){
      // Forgetting a vote could give a term two leaders.
      printf("mygres: %s is damaged\n", RAFT_PATH);
      return -1;
    }
    c->stored_term = raft_sector.term;
    c->stored_vote = raft_sector.voted_for;
    c->floor = raft_sector.floor;
  }
  c->enabled = 1;
  return 0;
}

static int
stored(struct cluster_state *c)
{
  return c->stored_term == c->raft.term && c->stored_vote == c->raft.voted_for;
}

static void
cluster_wake(struct shm_state *s)
{
  for(uint i = 0; i < s->cluster.file.nnodes; i++)
    if(s->cluster.links[i].alive)
      sync_signal(s->cluster.links[i].sem, 1);
}

// Put term and vote on the card, and that the log below floor is committed.
// No message that depends on them leaves before this is done: see stored().
static int
cluster_store(struct database *db, uint64 floor)
{
  struct shm_state *s = db->shm;
  struct cluster_state *c = &s->cluster;
  shared_lock(&s->lock);
  while(c->storing){
    shared_unlock(&s->lock);
    usleep(1000);
    shared_lock(&s->lock);
  }
  uint64 term = c->raft.term;
  int vote = c->raft.voted_for;
  if(floor < c->floor)
    floor = c->floor;
  if(stored(c) && floor == c->floor){
    shared_unlock(&s->lock);
    return 0;
  }
  c->storing = 1;
  shared_unlock(&s->lock);

  memset(&raft_sector, 0, sizeof(raft_sector));
  raft_sector.magic = NET_MAGIC;
  raft_sector.term = term;
  raft_sector.voted_for = vote;
  raft_sector.floor = floor;
  raft_sector.checksum = hash_bytes(&raft_sector, sizeof(raft_sector));
  int fd = open(RAFT_PATH, O_CREATE | O_RDWR);
  int ok = fd >= 0 && pwrite(fd, &raft_sector, sizeof(raft_sector), 0) ==
                        sizeof(raft_sector) && fsync(fd) == 0;
  if(fd >= 0)
    close(fd);
  if(!ok)
    printf("mygres: cannot write %s\n", RAFT_PATH);

  shared_lock(&s->lock);
  if(ok){
    c->stored_term = term;
    c->stored_vote = vote;
    c->floor = floor;
  }
  c->storing = 0;
  cluster_wake(s);
  shared_unlock(&s->lock);
  return ok ? 0 : -1;
}

// ---- called by the log code: access/xlog.c ----

int
cluster_semaphores(struct shm_state *s)
{
  int ok = 1;
  for(uint i = 0; i < MAX_NODES; i++)
    s->cluster.links[i].sem = -1;
  for(uint i = 0; s->cluster.enabled && i < s->cluster.file.nnodes; i++)
    ok = (s->cluster.links[i].sem = ok ? sync_create(SYNC_SEM, 0) : -1) >= 0 && ok;
  return ok ? 0 : -1;
}

// REDO replays the records that end at or below this.  After a start that is
// what the last checkpoint knew; later, commit.
uint64
cluster_limit(struct shm_state *s)
{
  struct cluster_state *c = &s->cluster;
  if(!c->enabled)
    return ~0UL;
  shared_lock(&s->lock);
  uint64 limit = c->started ? c->raft.commit :
                 c->floor > s->checkpoint_lsn ? c->floor : s->checkpoint_lsn;
  shared_unlock(&s->lock);
  return limit;
}

// No node needs the log below this from here.  Lock held.
uint64
cluster_keep(struct shm_state *s)
{
  return s->cluster.enabled ? s->cluster.everywhere : ~0UL;
}

// The checkpointer has copied the pages up to lsn.  Wait until all of that is
// committed, and note it: a crash while main.db is written leaves pages of
// before and after, which only a REDO up to lsn puts right.
int
cluster_before_checkpoint(struct database *db, uint64 lsn)
{
  struct shm_state *s = db->shm;
  for(uint i = 0; ; i++){
    shared_lock(&s->lock);
    int ready = s->ready, done = s->cluster.raft.commit >= lsn;
    shared_unlock(&s->lock);
    if(!ready || (!done && i == 500))
      return -1;
    if(done)
      break;
    usleep(10000);
  }
  return cluster_store(db, lsn);
}

// Shared memory was read from the files; the log ends at flushed_lsn.
void
cluster_recovered(struct shm_state *s)
{
  struct cluster_state *c = &s->cluster;
  uint64 now = clock_us();
  shared_lock(&s->lock);
  if(!c->started){
    uint64 commit = c->floor > s->checkpoint_lsn ? c->floor : s->checkpoint_lsn;
    if(commit > c->flushed_lsn)
      commit = c->flushed_lsn;
    raft_init(&c->raft, c->file.self, c->file.nnodes, c->stored_term,
              c->stored_vote, commit, now, RAFT_ELECTION_US, now ^ getpid());
    c->started = 1;
  } else
    raft_resign(&c->raft, now);
  c->writable = 0;
  c->ring_head = c->ring_tail = 0;
  c->queued_term = c->last_term;
  shared_unlock(&s->lock);
}

// A record of the primary gets its place in the log.  Lock held.
void
cluster_queued(struct shm_state *s, struct wal_record *w)
{
  struct cluster_state *c = &s->cluster;
  w->term = c->raft.term;
  w->prev_term = c->queued_term;
  c->queued_term = w->term;
  if(WAL_IS_PAGE(w))
    return;                       // no transaction waits for it
  c->ring_end[c->ring_head % COMMIT_RING] = w->lsn + w->length;
  c->ring_txid[c->ring_head % COMMIT_RING] = w->txid;
  c->ring_head++;
}

// The primary's commit has moved: transactions become visible, and those who
// wait for them are done.  Lock held.
static void
cluster_committed(struct database *db)
{
  struct shm_state *s = db->shm;
  struct cluster_state *c = &s->cluster;
  while(c->ring_tail != c->ring_head &&
        c->ring_end[c->ring_tail % COMMIT_RING] <= c->raft.commit){
    s->durable_txid = c->ring_txid[c->ring_tail % COMMIT_RING];
    c->ring_tail++;
  }
  if(c->raft.role == RAFT_LEADER && c->raft.commit > c->raft.term_start)
    c->caught_up = 1;
  wake_flush_waiters(db, 0);
}

// This node is not the primary (any more).  Lock held.
static void
cluster_demote(struct database *db)
{
  struct shm_state *s = db->shm;
  struct cluster_state *c = &s->cluster;
  c->writable = 0;
  c->ring_head = c->ring_tail = 0;
  wake_flush_waiters(db, 1);      // nobody knows what becomes of their records
  if(s->ready && s->next_lsn > c->raft.commit){
    // The pages have records that the new primary may not have.
    s->ready = 0;
    s->wal_failed = WAL_RETRY;
    s->buf_used[0] = s->buf_used[1] = 0;
    sync_signal(s->ckpt_sem, 1);
  }
}

// Act on what a raft_...() call returned: first with the lock held ...
static void
cluster_react(struct database *db, int out)
{
  if(out & RAFT_RESIGNED)
    cluster_demote(db);
  if(out & RAFT_COMMIT)
    cluster_committed(db);
}

static void cluster_promote(struct database *db);
static void wake_applied(struct shm_state *s, int all);

// ... and then without it.
static void
cluster_finish(struct database *db, int out)
{
  if(out & RAFT_RESIGNED)
    printf("mygres: node %d is not the primary any more\n",
           db->shm->cluster.file.self);
  if(out & RAFT_STORE)
    cluster_store(db, 0);
  if(out & RAFT_LEAD)
    cluster_promote(db);
  if(out){
    shared_lock(&db->shm->lock);
    cluster_wake(db->shm);
    shared_unlock(&db->shm->lock);
  }
}

// The log on this node's card now ends at `end` with a record of `term`.  Lock
// held.
void
cluster_flushed(struct database *db, uint64 end, uint32 term)
{
  struct cluster_state *c = &db->shm->cluster;
  c->flushed_lsn = end;
  c->last_term = term;
  cluster_react(db, raft_advance(&c->raft, end));
  cluster_wake(db->shm);
}

// The log could not be written.  Lock held.
void
cluster_failed(struct shm_state *s)
{
  raft_resign(&s->cluster.raft, clock_us());
  s->cluster.writable = 0;
  s->cluster.ring_head = s->cluster.ring_tail = 0;
}

// ---- the log of a standby ----

// Become the owner of WAL file I/O.  Lock held; it is dropped while waiting.
static int
own_flush(struct shm_state *s)
{
  while(s->flushing || s->ckpt_waiting){
    shared_unlock(&s->lock);
    usleep(1000);
    shared_lock(&s->lock);
    if(s->shutdown)
      return -1;
  }
  s->flushing = 1;
  return 0;
}

static void
cluster_broken(struct shm_state *s)
{
  shared_lock(&s->lock);
  s->ready = 0;
  s->wal_failed = WAL_UNKNOWN;
  shared_unlock(&s->lock);
  printf("mygres: the log cannot be written; stopped until 'mygres recover' "
         "succeeds\n");
}

// Throw away the log from `cut` on.  For the owner of the log.
static int
log_cut(struct shm_state *s, uint64 cut)
{
  shared_lock(&s->lock);
  uint cur = s->cur_seg, other = !cur;
  uint64 start[2] = { s->seg_start[0], s->seg_start[1] };
  shared_unlock(&s->lock);
  if(cut >= start[cur]){
    if(truncate_wal(cur, cut - start[cur]) < 0)
      return -1;
    shared_lock(&s->lock);
    s->seg_size[cur] = cut - start[cur];
    shared_unlock(&s->lock);
    return 0;
  }
  // The newer segment first: the older one alone is a valid log.
  if(cut < start[other] || truncate_wal(cur, 0) < 0 ||
     truncate_wal(other, cut - start[other]) < 0)
    return -1;
  shared_lock(&s->lock);
  s->seg_size[cur] = 0;
  s->seg_size[other] = cut - start[other];
  s->cur_seg = other;
  shared_unlock(&s->lock);
  return 0;
}

// Write records at the end of the log, which is at lsn.  For its owner.
static int
log_append(struct shm_state *s, uint64 lsn, void *data, uint length)
{
  shared_lock(&s->lock);
  uint seg = s->cur_seg;
  uint64 off = s->seg_size[seg];
  int fits = s->seg_start[seg] + off == lsn;
  shared_unlock(&s->lock);
  int r = fits ? append_wal(seg, off, data, length) : -2;
  if(r == 0){
    shared_lock(&s->lock);
    s->seg_size[seg] = off + length;
    shared_unlock(&s->lock);
  }
  return r;
}

// The end of the last own record that ends at or below limit, and its term.
// 0: the log does not go back that far.
static int
log_boundary(struct shm_state *s, uint64 limit, uint64 *lsn, uint32 *term)
{
  shared_lock(&s->lock);
  uint other = !s->cur_seg;
  uint64 at = s->seg_size[other] ? s->seg_start[other] : s->seg_start[s->cur_seg];
  uint64 end = s->cluster.flushed_lsn;
  *term = s->cluster.last_term;
  shared_unlock(&s->lock);
  if(limit < at)
    return 0;
  for(int first = 1; at < end; first = 0){
    if(read_wal_at(s, at, &link_record, 0) != 1)
      return 0;
    if(first)
      *term = link_record.prev_term;
    if(at + link_record.length > limit)
      break;
    at += link_record.length;
    *term = link_record.term;
  }
  *lsn = at;
  return 1;
}

// Put the log into pages[]: up to commit, or with `all` up to its end.  For the
// owner of the log.
static int
cluster_apply(struct database *db, int all)
{
  struct shm_state *s = db->shm;
  struct cluster_state *c = &s->cluster;
  for(;;){
    shared_lock(&s->lock);
    uint64 lsn = s->next_lsn, limit = all ? c->flushed_lsn : c->raft.commit;
    int ready = s->ready && (all || c->raft.role != RAFT_LEADER);
    shared_unlock(&s->lock);
    if(!ready)
      return -1;
    if(lsn >= limit)
      return 0;
    if(read_wal_at(s, lsn, &link_record, 1) != 1 ||
       lsn + link_record.length > limit){
      printf("mygres: cannot read the log at lsn=%l\n", lsn);
      return -1;
    }
    shared_lock(&s->lock);
    if(s->ready && s->next_lsn == lsn){
      apply_record(s, &link_record);
      s->next_lsn = lsn + link_record.length;
      if(!all)
        s->durable_txid = s->db_txid;   // queries see it from now on
      wake_applied(s, 0);
      if(s->next_lsn - s->checkpoint_lsn >= WAL_CHECKPOINT_BYTES &&
         !s->ckpt_requested){
        s->ckpt_requested = 1;
        sync_signal(s->ckpt_sem, 1);
      }
    }
    shared_unlock(&s->lock);
  }
}

// A majority voted for this node.  A primary has its whole log in the pages, so
// that goes first.  Then it writes a record of its term that changes nothing:
// when that has its majority, so has everything before it.
static void
cluster_promote(struct database *db)
{
  struct shm_state *s = db->shm;
  struct cluster_state *c = &s->cluster;
  shared_lock(&s->lock);
  if(!raft_won(&c->raft) || !stored(c) || own_flush(s) < 0){
    shared_unlock(&s->lock);
    return;
  }
  // Another process may have done it while we waited for the log.
  if(!raft_won(&c->raft)){
    release_flush(db);
    shared_unlock(&s->lock);
    return;
  }
  uint64 term = c->raft.term;
  shared_unlock(&s->lock);
  int ok = cluster_apply(db, 1) == 0;
  shared_lock(&s->lock);
  ok = ok && raft_won(&c->raft) && c->raft.term == term && s->ready &&
       s->next_lsn == c->flushed_lsn;
  if(ok){
    raft_lead(&c->raft, c->flushed_lsn, c->last_term, clock_us());
    c->queued_term = c->last_term;
    c->ring_head = c->ring_tail = 0;
    memset(&link_record, 0, WAL_HEADER_SIZE);
    link_record.length = WAL_HEADER_SIZE;
    link_record.txid = s->db_txid;
    link_record.target_count = s->nrows;
    wal_queue(s, &link_record);
    c->writable = 1;
    flush_group(db, 0);
  } else if(c->raft.role != RAFT_LEADER)
    cluster_demote(db);           // the pages may be ahead of commit now
  release_flush(db);
  shared_unlock(&s->lock);
  if(ok)
    printf("mygres: node %d is the primary of term %l\n", c->file.self, term);
}

// ---- links ----

static struct cluster_proc *
proc_alloc(struct shm_state *s, int peer, uint generation)
{
  struct cluster_proc *p = 0;
  shared_lock(&s->lock);
  for(uint i = 0; i < CLUSTER_PROCS && p == 0; i++)
    if(!s->cluster.procs[i].used)
      p = &s->cluster.procs[i];
  if(p){
    p->used = 1;
    p->pid = 0;
    p->blocked = IO_BUSY;
    p->done = 0;
    p->peer = peer;
    p->generation = generation;
  }
  shared_unlock(&s->lock);
  return p;
}

static void
proc_free(struct shm_state *s, struct cluster_proc *p)
{
  shared_lock(&s->lock);
  p->pid = 0;
  p->used = 0;
  shared_unlock(&s->lock);
}

// read() and write() on a socket, in a way that lets the ticker kill the
// process while it hangs in there and at no other time.
static int
link_io(struct cluster_proc *me, int fd, void *data, uint n, int out)
{
  for(uint done = 0; done < n; ){
    atomic_publish(&me->blocked, IO_BLOCKED);
    int r = out ? write(fd, (uchar *)data + done, n - done) :
                  read(fd, (uchar *)data + done, n - done);
    if(!atomic_claim(&me->blocked, IO_BLOCKED, IO_BUSY))
      exit(0);                    // the ticker is about to kill us
    if(r <= 0)
      return -1;
    done += r;
  }
  return 0;
}

static int
link_send(struct database *db, struct cluster_proc *me, int fd, struct net_msg *m,
          void *records)
{
  m->magic = NET_MAGIC;
  m->from = db->shm->cluster.file.self;
  if(link_io(me, fd, m, sizeof(*m), 1) < 0)
    return -1;
  return m->length ? link_io(me, fd, records, m->length, 1) : 0;
}

// Records from the primary: compare them with the own log, write what is new,
// answer, and put into the pages what is committed.
static int
link_append(struct database *db, uint peer, uint generation, struct net_msg *m)
{
  struct shm_state *s = db->shm;
  struct cluster_state *c = &s->cluster;
  struct cluster_link *l = &c->links[peer];
  static struct raft_entry e[MAX_BATCH];
  static uint32 mine[MAX_BATCH], pos[MAX_BATCH + 1];
  static struct wal_record header;
  uint n = 0, skip = 0;
  uint64 cut = 0, now = clock_us();

  for(pos[0] = 0; pos[n] < m->length; n++){
    struct wal_record *w = (struct wal_record *)&link_in[pos[n]];
    if(n == MAX_BATCH || m->length - pos[n] < WAL_HEADER_SIZE ||
       w->length < WAL_HEADER_SIZE || w->length > m->length - pos[n] ||
       !valid_wal_record(w))
      return -1;
    e[n].lsn = w->lsn;
    e[n].length = w->length;
    e[n].term = w->term;
    pos[n + 1] = pos[n] + w->length;
  }

  shared_lock(&s->lock);
  if(l->generation != generation){
    shared_unlock(&s->lock);
    return -1;
  }
  l->heard = now;
  int out = raft_append(&c->raft, peer, m->term, now);
  cluster_react(db, out);
  int ok = (out & RAFT_OK) && s->wal_failed != WAL_UNKNOWN && own_flush(s) == 0;
  if(ok && (c->raft.term != m->term || c->raft.leader != (int)peer)){
    release_flush(db);            // things changed while we waited
    ok = 0;
  }
  l->append_term = c->raft.term;
  l->append_ok = 0;
  l->append_end = c->flushed_lsn;
  l->append_last_term = c->last_term;
  l->append_reply = !ok;
  uint64 my_end = c->flushed_lsn, commit = c->raft.commit;
  uint32 last = c->last_term;
  if(ok && m->c > c->everywhere)
    c->everywhere = m->c;
  shared_unlock(&s->lock);
  if(!ok){
    cluster_finish(db, out | RAFT_ASK);
    return 0;
  }

  // The log is ours now.  What does it have where the records are to go?
  int prev_ok = m->a == my_end ? m->x == last :
                m->a < my_end && m->a > commit &&
                read_wal_at(s, m->a, &header, 0) == 1 && header.prev_term == m->x;
  for(uint i = 0; i < n; i++)
    mine[i] = e[i].lsn >= commit && e[i].lsn < my_end &&
              read_wal_at(s, e[i].lsn, &header, 0) == 1 ? header.term : RAFT_NO_TERM;
  shared_lock(&s->lock);
  int match = raft_match(&c->raft, m->a, prev_ok, e, n, my_end, mine, &skip, &cut);
  shared_unlock(&s->lock);

  int r = 0;
  if(match == 0 && cut < my_end){
    // Records of a primary that did not last.  Nobody was told they are
    // committed.
    r = log_cut(s, cut) < 0 ? -2 : 0;
    my_end = cut;
    last = ((struct wal_record *)&link_in[pos[skip]])->prev_term;
  }
  if(match == 0 && r == 0 && skip < n){
    r = log_append(s, my_end, &link_in[pos[skip]], m->length - pos[skip]);
    my_end += m->length - pos[skip];
    last = e[n - 1].term;
  }
  if(r == -2)
    cluster_broken(s);

  shared_lock(&s->lock);
  if(match == 0 && r == 0){
    c->flushed_lsn = my_end;
    c->last_term = last;
    raft_follower_commit(&c->raft, m->b, m->a + m->length);
    l->append_ok = 1;
    l->append_end = m->a + m->length;
  }
  l->append_reply = r == 0;       // else the primary sends them again
  cluster_wake(s);
  shared_unlock(&s->lock);
  cluster_finish(db, out);
  if(match == 0 && r == 0)
    cluster_apply(db, 0);
  shared_lock(&s->lock);
  // With everything in the pages that the primary of this term had committed,
  // a query here sees no less than one that was answered before.
  if(match == 0 && r == 0 && m->z && s->ready && s->next_lsn >= m->b)
    c->caught_up = 1;
  release_flush(db);
  shared_unlock(&s->lock);
  return 0;
}

static int
link_handle(struct database *db, uint peer, uint generation, struct net_msg *m)
{
  struct shm_state *s = db->shm;
  struct cluster_state *c = &s->cluster;
  struct cluster_link *l = &c->links[peer];
  uint64 now = clock_us();
  int out = 0;

  if(m->type == MSG_APPEND)
    return link_append(db, peer, generation, m);
  if(m->length)
    return -1;
  shared_lock(&s->lock);
  if(l->generation != generation){
    shared_unlock(&s->lock);
    return -1;
  }
  l->heard = now;
  if(m->type == MSG_VOTE){
    out = raft_vote_request(&c->raft, peer, m->term, m->y, m->a, m->x,
                            c->flushed_lsn, c->last_term, now);
    l->vote_prevote = m->y;
    l->vote_granted = (out & RAFT_GRANT) != 0;
    l->vote_term = l->vote_granted ? m->term : c->raft.term;
    l->vote_reply = 1;
    out |= RAFT_ASK;              // wake the writer
  } else if(m->type == MSG_VOTE_REPLY)
    out = raft_vote_reply(&c->raft, peer, m->term, m->y, m->x, now);
  else if(m->type == MSG_APPEND_REPLY)
    out = raft_append_reply(&c->raft, peer, m->term, m->x, m->a, m->y,
                            c->flushed_lsn, now) | RAFT_ASK;
  else if(m->type == MSG_PING)
    raft_alive(&c->raft, peer, m->term, now);
  cluster_react(db, out);
  shared_unlock(&s->lock);
  cluster_finish(db, out);
  return 0;
}

static void
link_reader(struct database *db, int fd, uint peer, uint generation,
            struct cluster_proc *me)
{
  struct net_msg m;
  while(link_io(me, fd, &m, sizeof(m), 0) == 0 && m.magic == NET_MAGIC &&
        m.from == peer && m.length <= sizeof(link_in) &&
        (m.length == 0 || link_io(me, fd, link_in, m.length, 0) == 0) &&
        link_handle(db, peer, generation, &m) == 0)
    ;
  me->done = 1;
  sync_signal(db->shm->cluster.links[peer].sem, 1);
  exit(0);
}

// The node refused our records.  Find the place from which to send: the end of
// its log if ours has the same record there, else one record further back than
// the last time.
static int
link_reposition(struct database *db, uint peer, uint64 term)
{
  struct shm_state *s = db->shm;
  struct raft *r = &s->cluster.raft;
  shared_lock(&s->lock);
  uint64 end = r->probe_end[peer], next = r->next[peer], lsn = 0;
  uint32 end_term = r->probe_term[peer], t = 0;
  shared_unlock(&s->lock);
  int found = log_boundary(s, end, &lsn, &t) && lsn == end && t == end_term;
  if(!found){
    uint64 limit = end < next ? end : next;
    found = limit > 0 && log_boundary(s, limit - 1, &lsn, &t);
  }
  shared_lock(&s->lock);
  int valid = r->role == RAFT_LEADER && r->term == term && r->probe[peer];
  if(valid && found)
    raft_reposition(r, peer, lsn, t);
  else if(valid){
    r->probe[peer] = 0;           // try again later
    raft_sent(r, peer, r->next[peer], r->next_term[peer], clock_us());
  }
  shared_unlock(&s->lock);
  if(valid && !found)
    printf("mygres: node %d is too far behind: this node's log does not go back "
           "to lsn=%l\n", peer, end < next ? end : next);
  return valid && found;
}

// The primary sends the next records of its log, or none: a heartbeat.
static int
link_records(struct database *db, struct cluster_proc *me, int fd, uint peer,
             uint generation, uint64 term)
{
  struct shm_state *s = db->shm;
  struct cluster_state *c = &s->cluster;
  struct raft *r = &c->raft;
  struct net_msg m;

  shared_lock(&s->lock);
  int probe = r->probe[peer];
  shared_unlock(&s->lock);
  if(probe && !link_reposition(db, peer, term))
    return 0;
  shared_lock(&s->lock);
  uint64 next = r->next[peer], flushed = c->flushed_lsn;
  uint32 next_term = r->next_term[peer], end_term = next_term;
  shared_unlock(&s->lock);

  uint length = 0;
  if(next < flushed){
    uint max = flushed - next < sizeof(link_out) ? flushed - next : sizeof(link_out);
    int got = read_wal_bytes(s, next, link_out, max);
    for(uint n = 0; n < MAX_BATCH && got >= (int)(length + WAL_HEADER_SIZE); n++){
      struct wal_record *w = (struct wal_record *)&link_out[length];
      if(w->magic != WAL_MAGIC || w->lsn != next + length ||
         w->length < WAL_HEADER_SIZE || w->length > got - length)
        break;
      length += w->length;
      end_term = w->term;
    }
    if(length == 0)
      return 0;                   // the log changed under us; next time
  }

  memset(&m, 0, sizeof(m));
  shared_lock(&s->lock);
  int valid = r->role == RAFT_LEADER && r->term == term && r->next[peer] == next &&
              !r->probe[peer] && c->links[peer].generation == generation;
  if(valid){
    uint64 everywhere = raft_everywhere(r, flushed);
    if(everywhere > c->everywhere)
      c->everywhere = everywhere;
    raft_sent(r, peer, next + length, end_term, clock_us());
    m.b = r->commit;
    m.c = c->everywhere;
    m.z = r->commit > r->term_start;
  }
  shared_unlock(&s->lock);
  if(!valid)
    return 0;
  m.type = MSG_APPEND;
  m.term = term;
  m.a = next;
  m.x = next_term;
  m.length = length;
  return link_send(db, me, fd, &m, link_out);
}

static void
link_writer(struct database *db, int fd, uint peer, uint generation,
            struct cluster_proc *me, struct cluster_proc *reader)
{
  struct shm_state *s = db->shm;
  struct cluster_state *c = &s->cluster;
  struct cluster_link *l = &c->links[peer];
  struct raft *r = &c->raft;
  uint64 sent = 0;

  while(sync_wait(l->sem) == 0){
    struct net_msg m[3];
    uint n = 0;
    uint64 now = clock_us();
    memset(m, 0, sizeof(m));
    shared_lock(&s->lock);
    if(l->generation != generation || reader->done || s->shutdown){
      shared_unlock(&s->lock);
      break;
    }
    int open = stored(c);
    if(open && l->vote_reply){
      m[n].type = MSG_VOTE_REPLY;
      m[n].term = l->vote_term;
      m[n].x = l->vote_granted;
      m[n++].y = l->vote_prevote;
      l->vote_reply = 0;
    }
    if(open && l->append_reply){
      m[n].type = MSG_APPEND_REPLY;
      m[n].term = l->append_term;
      m[n].x = l->append_ok;
      m[n].a = l->append_end;
      m[n++].y = l->append_last_term;
      l->append_reply = 0;
    }
    if(open && r->role == RAFT_CANDIDATE && !(r->asked & 1U << peer)){
      r->asked |= 1U << peer;
      m[n].type = MSG_VOTE;
      m[n].term = r->term + r->prevote;
      m[n].y = r->prevote;
      m[n].a = c->flushed_lsn;
      m[n++].x = c->last_term;
    }
    int records = open && raft_send_due(r, peer, c->flushed_lsn, now);
    uint64 term = r->term, ping_term = open ? r->term : 0;
    shared_unlock(&s->lock);

    int ok = 1;
    for(uint i = 0; ok && i < n; i++)
      ok = link_send(db, me, fd, &m[i], 0) == 0;
    if(ok && records)
      ok = link_records(db, me, fd, peer, generation, term) == 0;
    if(n || records)
      sent = now;
    else if(ok && now >= sent + PING_US){
      m[0].type = MSG_PING;       // so that the other side knows the link lives
      m[0].term = ping_term;
      ok = link_send(db, me, fd, &m[0], 0) == 0;
      sent = now;
    }
    if(!ok)
      break;
  }
  me->done = 1;
  exit(0);
}

// Serve a connection to a node until it breaks.  -1: a child died in a way
// that may have left shared memory half changed.
static int
run_link(struct database *db, int fd, uint peer)
{
  struct shm_state *s = db->shm;
  struct cluster_link *l = &s->cluster.links[peer];
  struct cluster_proc *p[2];
  int status[2] = { 0, 0 };

  shared_lock(&s->lock);
  uint generation = ++l->generation;
  l->heard = clock_us();
  l->vote_reply = l->append_reply = 0;
  l->alive = 1;
  shared_unlock(&s->lock);
  p[0] = proc_alloc(s, peer, generation);
  p[1] = proc_alloc(s, peer, generation);
  for(uint i = 0; i < 2 && p[0] && p[1]; i++){
    int pid = fork();
    if(pid == 0){
      if(i == 0)
        link_reader(db, fd, peer, generation, p[0]);
      link_writer(db, fd, peer, generation, p[1], p[0]);
    }
    if(pid < 0)
      p[i]->done = 1;
    else
      p[i]->pid = pid;
  }
  close(fd);
  int bad = 0;
  for(uint i = 0; i < 2 && p[0] && p[1]; i++){
    if(p[i]->pid > 0)
      waitpid(p[i]->pid, &status[i], 0);
    bad |= status[i] != 0 && p[i]->blocked != IO_KILLED;
    sync_signal(l->sem, 1);       // the other one looks at done
  }
  for(uint i = 0; i < 2; i++)
    if(p[i])
      proc_free(s, p[i]);
  shared_lock(&s->lock);
  if(l->generation == generation)
    l->alive = 0;
  shared_unlock(&s->lock);
  return bad ? -1 : 0;
}

// A process of a link died, perhaps with the lock.  The postmaster cannot wait
// for it, so tell it the way a connection's monitor does.
static void
link_crashed(struct shm_state *s)
{
  if(!s->shutdown){
    printf("mygres: a replication process died\n");
    kill_process(s->checkpointer_pid);
  }
  exit(1);
}

static void
dialer(struct database *db, uint peer)
{
  struct shm_state *s = db->shm;
  struct cluster_file *f = &s->cluster.file;
  for(;;){
    struct cluster_proc *me = proc_alloc(s, -1, 0);
    int status = 0, pid = me ? fork() : -1;
    if(pid == 0){
      struct net_msg m;
      int fd = cluster_dial(f->host[peer], f->port[peer]);
      if(fd < 0)
        exit(0);
      memset(&m, 0, sizeof(m));
      m.type = MSG_HELLO;
      m.x = f->nnodes;
      if(link_send(db, me, fd, &m, 0) == 0 && run_link(db, fd, peer) < 0)
        link_crashed(s);
      exit(0);
    }
    if(pid > 0){
      me->pid = pid;
      waitpid(pid, &status, 0);
    }
    if(me)
      proc_free(s, me);
    usleep(RAFT_ELECTION_US / 2);
  }
}

// A backend of another node wants this one to run statements of its client:
// tcop/gateway.c.  From here on the connection speaks PostgreSQL's protocol, and
// this process is the monitor of a backend, as the listener's children are.
static void
sql_session(struct database *db, int fd, uint peer)
{
  int conn = connection_claim(db->shm);
  if(conn < 0){
    pq_init(fd);
    fail("53300", "the primary has no room for another session");
    pq_error("ERROR", &last_error);
    pq_flush();
    exit(0);
  }
  connection_monitor(db, fd, conn, peer);
}

static void
acceptor(struct database *db)
{
  struct shm_state *s = db->shm;
  struct cluster_file *f = &s->cluster.file;
  int listener = socket_listen(f->port[f->self], 4);
  if(listener < 0){
    printf("mygres: cannot listen on cluster port %d\n", f->port[f->self]);
    exit(1);
  }
  for(;;){
    int fd = socket_accept(listener);
    if(fd < 0)
      exit(1);
    while(waitpid(-1, 0, 1) > 0)
      ;
    struct cluster_proc *me = proc_alloc(s, -1, 0);
    int pid = me ? fork() : -1;
    if(pid == 0){
      struct net_msg m;
      close(listener);
      me->pid = getpid();
      int ok = link_io(me, fd, &m, sizeof(m), 0) == 0 && m.magic == NET_MAGIC &&
               m.x == f->nnodes && m.from < f->nnodes && m.from != f->self &&
               m.length == 0;
      if(ok && m.type == MSG_HELLO && run_link(db, fd, m.from) < 0)
        link_crashed(s);
      proc_free(s, me);
      if(ok && m.type == MSG_SQL)
        sql_session(db, fd, m.from);
      exit(0);
    }
    if(pid < 0 && me)
      proc_free(s, me);
    close(fd);
  }
}

// Kill the processes of a link that hang in read() or write() though the link
// is over: nothing arrived for too long, or there is a newer connection.  Lock
// held.
static void
ticker_kill(struct shm_state *s, uint64 now)
{
  struct cluster_state *c = &s->cluster;
  for(uint i = 0; i < CLUSTER_PROCS; i++){
    struct cluster_proc *p = &c->procs[i];
    if(!p->used || p->pid <= 0 || p->done)
      continue;
    if(p->peer < 0)
      continue;                   // not one of a link
    struct cluster_link *l = &c->links[p->peer];
    // Another process may have stored a time after ours.
    int over = l->generation != p->generation ||
               (now > l->heard && now - l->heard >= LINK_SILENT);
    for(uint j = 0; j < CLUSTER_PROCS; j++)   // or the other one has given up
      over |= c->procs[j].used && c->procs[j].done &&
              c->procs[j].peer == p->peer && c->procs[j].generation == p->generation;
    if(!over)
      continue;
    if(atomic_claim(&p->blocked, IO_BLOCKED, IO_KILLED)){
      p->done = 1;
      kill_process(p->pid);
      sync_signal(l->sem, 1);
    }
  }
}

static void
ticker(struct database *db)
{
  struct shm_state *s = db->shm;
  struct cluster_state *c = &s->cluster;
  for(;;){
    usleep(TICK_US);
    uint64 now = clock_us();
    shared_lock(&s->lock);
    int out = s->ready ? raft_tick(&c->raft, now) : 0;
    cluster_react(db, out);
    uint64 everywhere = raft_everywhere(&c->raft, c->flushed_lsn);
    if(everywhere > c->everywhere)
      c->everywhere = everywhere;
    ticker_kill(s, now);
    wake_applied(s, 1);           // so that they see how long they have waited
    if(!stored(c))
      out |= RAFT_STORE;
    if(raft_won(&c->raft))
      out |= RAFT_LEAD;           // could not take over at the first try
    cluster_wake(s);
    shared_unlock(&s->lock);
    cluster_finish(db, out);
  }
}

// The process that the postmaster starts.  It never returns.
void
cluster_main(struct database *db)
{
  struct shm_state *s = db->shm;
  struct cluster_file *f = &s->cluster.file;
  db->self = MAX_BACKENDS;        // no entry in waiters[]
  printf("mygres: node %d of a cluster of %d, port %d\n", f->self, f->nnodes,
         f->port[f->self]);
  for(uint i = 0; i < f->self + 2; i++){
    struct cluster_proc *p = proc_alloc(s, -1, 0);
    int pid = p ? fork() : -1;
    if(pid == 0){
      if(i < f->self)
        dialer(db, i);
      if(i == f->self)
        acceptor(db);
      ticker(db);
    }
    if(pid < 0)
      exit(1);
    p->pid = pid;
  }
  wait(0);
  exit(1);
}

// Runs where stop_server() does, and must not take the lock either.
// ---- for the backends ----

// The node that takes changes: this one, another one, or -1 while a majority has
// not agreed on one (or this node has not heard of it).
int
cluster_primary(struct shm_state *s)
{
  struct cluster_state *c = &s->cluster;
  if(!c->enabled)
    return 0;
  shared_lock(&s->lock);
  int primary = c->raft.role == RAFT_LEADER ? (c->writable ? (int)c->file.self : -1) :
                c->raft.leader == (int)c->file.self ? -1 : c->raft.leader;
  shared_unlock(&s->lock);
  return primary;
}

// Has something arrived from the node lately?
int
cluster_link_ok(struct shm_state *s, uint peer)
{
  struct cluster_link *l = &s->cluster.links[peer];
  uint64 now = clock_us();
  shared_lock(&s->lock);
  int ok = l->alive && (now <= l->heard || now - l->heard < LINK_SILENT);
  shared_unlock(&s->lock);
  return ok;
}

// A connection on which the node runs SQL for us: sql_session().
int
cluster_sql_dial(struct database *db, uint peer)
{
  struct cluster_file *f = &db->shm->cluster.file;
  struct net_msg m;
  int fd = cluster_dial(f->host[peer], f->port[peer]);
  if(fd < 0)
    return -1;
  memset(&m, 0, sizeof(m));
  m.magic = NET_MAGIC;
  m.type = MSG_SQL;
  m.from = f->self;
  m.x = f->nnodes;
  for(uint done = 0; done < sizeof(m); ){
    int n = write(fd, (uchar *)&m + done, sizeof(m) - done);
    if(n <= 0){
      close(fd);
      return -1;
    }
    done += n;
  }
  return fd;
}

// The log below this is committed: what a transaction did that has just ended
// here is below it.
uint64
cluster_position(struct shm_state *s)
{
  shared_lock(&s->lock);
  uint64 lsn = s->cluster.raft.commit;
  shared_unlock(&s->lock);
  return lsn;
}

// Those who wait in cluster_wait_applied().  Lock held.
static void
wake_applied(struct shm_state *s, int all)
{
  for(uint i = 0; i < MAX_BACKENDS; i++){
    struct waiter *w = &s->waiters[i];
    if(w->state == WAIT_PENDING && w->kind == WAIT_APPLY &&
       (all || w->txid <= s->next_lsn))
      sync_signal(w->sem, 1);
  }
}

// Wait until queries on this node see the log below lsn.  -1: they do not, and
// will not soon; the caller asks the primary instead.
int
cluster_wait_applied(struct database *db, uint64 lsn)
{
  struct shm_state *s = db->shm;
  struct waiter *w = &s->waiters[db->self];
  uint64 start = clock_us();
  int ok;
  shared_lock(&s->lock);
  while(!(ok = s->ready && s->cluster.caught_up && s->next_lsn >= lsn) &&
        clock_us() - start < RAFT_ELECTION_US){
    w->kind = WAIT_APPLY;
    w->txid = lsn;
    w->state = WAIT_PENDING;
    shared_unlock(&s->lock);
    int r = sync_wait(w->sem);
    shared_lock(&s->lock);
    if(r < 0)
      break;
  }
  w->state = WAIT_IDLE;
  shared_unlock(&s->lock);
  return ok ? 0 : -1;
}

void
cluster_stop(struct shm_state *s)
{
  for(uint i = 0; i < CLUSTER_PROCS; i++)
    kill_process(s->cluster.procs[i].pid);
  for(uint i = 0; i < MAX_NODES; i++)
    if(s->cluster.enabled)
      destroy_semaphore(s->cluster.links[i].sem);
}

#ifndef MYGRES_HOST
#include <uapi/socket.h>
uint32 inet_addr(const char *);

int
cluster_dial(char *host, int port)
{
  struct sockaddr_in a;
  int fd = socket(AF_INET, SOCK_STREAM, 0);
  if(fd < 0)
    return -1;
  memset(&a, 0, sizeof(a));
  a.sin_family = AF_INET;
  a.sin_port = (port & 0xff) << 8 | (port >> 8 & 0xff);
  a.sin_addr.s_addr = inet_addr(host);
  if(connect(fd, &a, sizeof(a)) < 0){
    close(fd);
    return -1;
  }
  return fd;
}
#endif
