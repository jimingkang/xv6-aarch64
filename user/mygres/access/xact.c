#include "user/mygres/mygres.h"

// Transactions.  Changes are staged in shared memory, where they are also the row
// locks; COMMIT turns them into one log record.

static struct wal_record commit_record;

// ---- savepoints ----

// What a transaction has changed so far is all in its entry in staged[], and so
// are its row locks.  A savepoint is a copy of that entry, kept by the backend;
// ROLLBACK TO puts the copy back.  PostgreSQL has to give the work after a
// savepoint a transaction number of its own (a subtransaction), because its
// changes are in the tables already and must be told apart there.  Here nothing
// has left the backend's own corner of shared memory.
struct savepoint {
  char *name;                     // one piece of memory: the name, ops, data
  struct staged_op *ops;
  uchar *data;
  uint nops, used;
};

static struct savepoint savepoints[MAX_SAVEPOINTS];
static uint nsavepoints;

// Forget the savepoints from number n on.
static void
savepoints_drop(uint n)
{
  while(nsavepoints > n)
    free(savepoints[--nsavepoints].name);
}

// The newest one of that name, or -1 after fail().
static int
savepoint_find(char *name)
{
  for(int i = nsavepoints; i-- > 0; )
    if(strcmp(savepoints[i].name, name) == 0)
      return i;
  return fail("3B001", "savepoint \"%s\" does not exist", name);
}

static void
savepoint_restore(struct database *db, struct savepoint *p)
{
  shared_lock(&db->shm->lock);
  staged_restore(db, p->ops, p->nops, p->data, p->used);
  shared_unlock(&db->shm->lock);
}

int
tx_savepoint(struct database *db, struct transaction *tx, char *name)
{
  struct staged_tx *mine = &db->shm->staged[db->self];
  if(nsavepoints == MAX_SAVEPOINTS)
    return fail("54000", "a transaction can have at most %d savepoints at the "
                         "same time", MAX_SAVEPOINTS);
  // Nobody else changes this entry, so its size can be read without the lock.
  struct savepoint *p = &savepoints[nsavepoints];
  uint length = ROUND8(strlen(name) + 1), bytes = mine->nops * sizeof(mine->ops[0]);
  p->nops = mine->nops;
  p->used = mine->used;
  if((p->name = malloc(length + bytes + p->used)) == 0)
    return fail("53200", "out of memory");
  strcpy(p->name, name);
  p->ops = (struct staged_op *)(p->name + length);
  p->data = (uchar *)p->ops + bytes;
  shared_lock(&db->shm->lock);
  memmove(p->ops, mine->ops, bytes);
  memmove(p->data, mine->data, p->used);
  shared_unlock(&db->shm->lock);
  nsavepoints++;
  TRACE(1, "savepoint %s: a copy of the %d entries in staged[%d]", name, p->nops,
        db->self);
  return 0;
}

// Undo what was done since the savepoint, which stays.  The transaction can go
// on after this even if a statement had failed.
int
tx_rollback_to(struct database *db, struct transaction *tx, char *name)
{
  int n = savepoint_find(name);
  if(n < 0)
    return -1;
  savepoint_restore(db, &savepoints[n]);
  savepoints_drop(n + 1);
  tx->failed = 0;
  return 0;
}

// Forget the savepoint and those after it.  What was done since stays.
int
tx_release(struct database *db, struct transaction *tx, char *name)
{
  int n = savepoint_find(name);
  if(n < 0)
    return -1;
  savepoints_drop(n);
  return 0;
}

void
tx_begin(struct database *db, struct transaction *tx, uint32 isolation)
{
  savepoints_drop(0);
  memset(tx, 0, sizeof(*tx));
  tx->active = 1;
  tx->isolation = isolation;
  tx->epoch = db->shm->epoch;
}

// Forget a transaction, committed or not.
void
tx_end(struct database *db, struct transaction *tx)
{
  struct shm_state *s = db->shm;
  shared_lock(&s->lock);
  lock_release_all(db);
  s->snapshots[db->self] = 0;
  shared_unlock(&s->lock);
  savepoints_drop(0);
  memset(tx, 0, sizeof(*tx));
}

// After an error: drop the changes and locks now, but stay in the transaction
// until the client ends it.  Nothing of it can be committed any more.
//
// With a savepoint, the client may still go back to it.  So only what was done
// since the newest one is dropped now: no ROLLBACK TO could keep that.  The rest
// stays, and with it the locks that protect it and the snapshot.
void
tx_fail(struct database *db, struct transaction *tx)
{
  if(nsavepoints){
    savepoint_restore(db, &savepoints[nsavepoints - 1]);
    tx->failed = 1;
    return;
  }
  tx_end(db, tx);
  tx->active = tx->block = tx->failed = 1;
}

int
tx_uses_snapshot(struct transaction *tx)
{
  return tx->isolation == ISO_REPEATABLE_READ ||
         tx->isolation == ISO_SERIALIZABLE;
}

// Is the shared area usable, and still the one the transaction started with?
// Lock held.
int
tx_check(struct shm_state *s, struct transaction *tx)
{
  if(!s->ready)
    return fail("57P03", "the database is not ready");
  if(s->cluster.enabled && !s->cluster.caught_up)
    return fail("57P03", "this node has not heard from the primary of the "
                         "cluster yet");
  if(tx->epoch != s->epoch)
    return fail("40001", "the database was reloaded from disk; "
                         "retry the transaction");
  return 0;
}

// Choose what the next statement sees.
int
tx_statement_start(struct database *db, struct transaction *tx)
{
  int r = 0;
  tx->queried = 1;
  if(tx->isolation == ISO_READ_UNCOMMITTED || (tx_uses_snapshot(tx) && tx->snapshot)){
    shared_lock(&db->shm->lock);
    r = tx_check(db->shm, tx);
    shared_unlock(&db->shm->lock);
    return r;
  }
  snapshot_release(db, tx);
  return snapshot_take(db, tx);
}

// changed: number of rows changed.  A statement may have looked at commits that
// are not durable yet.  Its answer must not come out before they are, unless it
// waits for its own commit anyway.
int
tx_statement_end(struct database *db, struct transaction *tx, uint changed)
{
  if(!tx_uses_snapshot(tx))
    snapshot_release(db, tx);
  uint64 needs = tx->needs;
  tx->needs = 0;
  if(needs == 0 || (changed && !tx->block))
    return 0;
  shared_lock(&db->shm->lock);
  return wait_durable(db, needs) == 0 ? 0 :
         fail("58030", "could not write the log");
}

// Serializable: if nothing that the transaction read has changed since its
// snapshot, it could just as well have run entirely now.  One that only reads
// belongs at its snapshot.  Lock held.
static int
reads_changed(struct shm_state *s, struct transaction *tx)
{
  if(tx->isolation != ISO_SERIALIZABLE || tx->snapshot == 0)
    return 0;
  if(tx->read_all && s->db_txid > tx->snapshot - 1)
    return 1;
  for(uint i = 0; i < tx->nreads; i++)
    if(range_changed(s, &tx->reads[i], tx->snapshot - 1))
      return 1;
  return 0;
}

// A new row in pg_index: fill the index.  It is not used before the commit is
// applied.  Lock held.
static int
build_new_index(struct shm_state *s, struct db_row *row)
{
  static struct table_def t;
  uint column = (row->key & 31) - 1;
  struct table_def *old = catalog_by_id(s, row->key >> 5);
  if(old == 0)
    return 0;                     // the table is new too
  t = *old;
  catalog_read_index(row, &t.columns[column]);
  return index_build(s, &t, column, t.columns[column].index == INDEX_UNIQUE);
}

#define NO_ROOM (-2)

// Give a new row its tid and offset.  It stays where it is if it is not longer
// than before.  Returns NO_ROOM if no page has that much room in one piece.
// Lock held.
static int
place_row(struct shm_state *s, struct table_def *t, uint length, int old,
          uint *offset)
{
  if(s->index.nitems + s->index.nsecondary +
     (commit_record.nops + 1) * (1 + t->ncolumns) > BT_LIMIT)
    return fail("53100", "there is no space left for indexes");
  if(old >= 0){
    struct slot *slot = &s->pages[TID_PAGE(old)].slots[TID_SLOT(old)];
    *offset = slot->offset;
    if(ROUND8(slot->length) >= length)
      return old;
  }
  int tid = page_allocate(s, length, offset);
  return tid < 0 ? NO_ROOM : tid;
}

// Turn the staged changes into a log record.  Returns NO_ROOM if a row of *need
// bytes found no place; the places of the other rows are given back then.  Lock
// held.
static int
build_record(struct database *db, struct transaction *tx, uint *need)
{
  struct shm_state *s = db->shm;
  struct staged_tx *mine = &s->staged[db->self];
  struct db_row *new_index = 0;
  struct wal_op *wo;
  uint used = 0;
  uint64 needs = 0;
  int result = -1;

  memset(&commit_record, 0, WAL_HEADER_SIZE);
  commit_record.txid = s->db_txid + 1;
  commit_record.target_count = s->nrows;
  for(uint i = 0; i < mine->nops; i++){
    struct staged_op *op = &mine->ops[i];
    if(op->type == OP_LOCK)
      continue;
    struct table_def *t = catalog_by_id(s, op->table);
    if(t == 0){
      fail("42P01", "a table changed by the transaction was dropped");
      goto failed;
    }
    int old = btree_lookup(s, op->table, op->key);
    wo = (struct wal_op *)&commit_record.ops[used];
    memset(wo, 0, sizeof(*wo));
    if(op->type == OP_DELETE){
      if(old < 0)
        continue;                 // inserted and deleted again
      commit_record.target_count--;
      if(op->table == PG_CLASS)
        commit_record.target_count -= catalog_drop_rows(s, op->key, 0);
      wo->row.table = op->table;
      wo->row.key = op->key;
    } else {
      struct db_row *row = staged_row(mine, op);
      if(index_conflict(s, db->self, t, row, &needs) < 0)
        goto failed;
      uint offset;
      int tid = place_row(s, t, ROW_SIZE(row), old, &offset);
      if(tid < 0){
        result = tid;
        *need = ROW_SIZE(row);
        goto failed;
      }
      if(old < 0)
        commit_record.target_count++;
      wo->tid = tid;
      wo->offset = offset;
      memmove(&wo->row, row, ROW_SIZE(row));
      if(op->table == PG_INDEX)
        new_index = &wo->row;
    }
    wo->type = op->type;
    wo->old = old < 0 ? NO_TID : old;
    wo->row.xmin = commit_record.txid;
    seal_row(&wo->row);
    uint end = 16 + ROW_SIZE(&wo->row);
    memset((uchar *)wo + end, 0, WAL_OP_SIZE(wo) - end);
    used += WAL_OP_SIZE(wo);
    commit_record.nops++;
  }
  commit_record.length = WAL_HEADER_SIZE + used;
  if(commit_record.nops)
    TRACE(2, "log record for tx %l: %d changes, %d bytes", commit_record.txid,
          commit_record.nops, commit_record.length);
  if(commit_record.nops && reads_changed(s, tx)){
    fail("40001", "could not serialize access due to read/write "
                  "dependencies among transactions; retry the transaction");
    goto failed;
  }
  // Nothing can fail any more after this.
  if(new_index == 0 || build_new_index(s, new_index) == 0)
    return 0;
failed:
  wo = (struct wal_op *)commit_record.ops;
  for(uint i = 0; i < commit_record.nops; i++){
    if(wo->type == OP_PUT && wo->old != wo->tid)
      page_set_slot(s, wo->tid, 0, 0);
    wo = (struct wal_op *)((uchar *)wo + WAL_OP_SIZE(wo));
  }
  return result;
}

// A row may find no place although some page has enough room for it, in several
// pieces.  Such a page is tidied up, and the record is built again from the
// start: none of its rows has a place in that page then, so the page that goes
// into the log has committed rows only.  Lock held.
static int
prepare_record(struct database *db, struct transaction *tx)
{
  for(;;){
    uint need;
    int r = build_record(db, tx, &need);
    if(r != NO_ROOM)
      return r;
    int page = page_fragmented(db->shm, need);
    if(page < 0 || wal_compact(db->shm, page) < 0)
      return fail("53100", "the database is full");
  }
}

// In a cluster only the primary takes changes.  Lock held.
static int
standby_check(struct database *db)
{
  struct shm_state *s = db->shm;
  struct staged_tx *mine = &s->staged[db->self];
  int changes = 0;
  for(uint i = 0; i < mine->nops; i++)
    changes |= mine->ops[i].type != OP_LOCK;
  if(!changes || !s->cluster.enabled || s->cluster.writable)
    return 0;
  int leader = s->cluster.raft.leader;
  if(leader < 0 || leader == (int)s->cluster.file.self)
    return fail("25006", "this node is a standby, and the cluster has no primary "
                         "at the moment");
  return fail("25006", "this node is a standby; the primary is node %d", leader);
}

// Returns 0 once the transaction is durable in the log, or -1 if nothing was
// changed.  The caller ends the transaction either way.  wal_only does not ask
// for a checkpoint, to keep the change out of main.db for a crash test.
int
tx_commit(struct database *db, struct transaction *tx, int wal_only)
{
  struct shm_state *s = db->shm;
  shared_lock(&s->lock);
  if(s->staged[db->self].nops)
    TRACE(1, "%d entries in staged[%d], db_txid=%l, durable_txid=%l",
          s->staged[db->self].nops, db->self, s->db_txid, s->durable_txid);
  if(tx_check(s, tx) < 0 || standby_check(db) < 0 || prepare_record(db, tx) < 0){
    shared_unlock(&s->lock);
    return -1;
  }
  if(commit_record.nops == 0){
    shared_unlock(&s->lock);
    return 0;
  }
  // Later transactions may build on these rows right away.  They follow in the
  // log, so they cannot become durable without this one.  Readers do not see
  // them before that.
  wal_queue(s, &commit_record);
  lock_release_all(db);
  if(wait_durable(db, commit_record.txid) < 0)
    return s->cluster.enabled && !s->cluster.writable ?
           fail("08007", "this node stopped being the primary before a majority "
                         "confirmed the commit; it may or may not have happened") :
           fail("58030", "could not write the log");

  shared_lock(&s->lock);
  s->commits++;
  // A cluster node may have to keep its log beyond the checkpoint.
  int request = !wal_only && !s->ckpt_requested &&
                (s->cluster.enabled ? s->next_lsn - s->checkpoint_lsn :
                                      s->seg_size[s->cur_seg]) >= WAL_CHECKPOINT_BYTES;
  if(request)
    s->ckpt_requested = 1;
  TRACE(1, "tx %l is committed: a power cut cannot undo it%s", commit_record.txid,
        request ? "; ask for a checkpoint" : "");
  shared_unlock(&s->lock);
  if(request)
    sync_signal(s->ckpt_sem, 1);
  if(wal_only)
    printf("mygres: WAL durable tx=%l lsn=%l operations=%d; "
           "DB pages not written\n", commit_record.txid, commit_record.lsn, commit_record.nops);
  return 0;
}
