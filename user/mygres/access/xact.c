#include "user/mygres/mygres.h"

// Transactions.  Changes are staged in shared memory, where they are also the row
// locks; COMMIT turns them into one log record.

static struct wal_record commit_record;

void
tx_begin(struct database *db, struct transaction *tx, uint32 isolation)
{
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
  memset(tx, 0, sizeof(*tx));
}

// After an error: drop the changes and locks now, but stay in the transaction
// until the client ends it.  Nothing of it can be committed any more.
void
tx_fail(struct database *db, struct transaction *tx)
{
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

// Turn the staged changes into a log record.  Lock held.
static int
build_record(struct database *db, struct transaction *tx)
{
  struct shm_state *s = db->shm;
  struct staged_tx *mine = &s->staged[db->self];
  uint slot_from = s->free_hint;

  memset(&commit_record, 0, WAL_HEADER_SIZE);
  commit_record.txid = s->db_txid + 1;
  commit_record.target_count = s->nrows;
  for(uint i = 0; i < mine->nops; i++){
    struct staged_op *op = &mine->ops[i];
    if(op->type == OP_LOCK)
      continue;
    if(catalog_by_id(s, op->row.table) == 0)
      return fail("42P01", "a table changed by the transaction was dropped");
    int slot = btree_lookup(s, op->row.table, op->row.key);
    if(op->type == OP_DELETE){
      if(slot < 0)
        continue;                 // inserted and deleted again
      commit_record.target_count--;
      if(op->row.table == PG_CLASS)
        commit_record.target_count -= catalog_drop_rows(s, op->row.key, 1);
    } else if(slot < 0){
      slot = heap_allocate(s, slot_from);
      if(slot < 0)
        return fail("53100", "the database is full (%d rows)", MAX_ROWS);
      slot_from = slot + 1;
      commit_record.target_count++;
    }
    struct wal_op *wo = &commit_record.ops[commit_record.nops++];
    memset(wo, 0, sizeof(*wo));
    wo->type = op->type;
    wo->slot = slot;
    wo->row = op->row;
    if(op->type == OP_DELETE){
      wo->row.state = ROW_TOMB;
      wo->row.length = 0;
      memset(wo->row.data, 0, ROW_DATA);
    }
    wo->row.txid = commit_record.txid;
    seal_row(&wo->row);
  }
  if(commit_record.nops && reads_changed(s, tx))
    return fail("40001", "could not serialize access due to read/write "
                         "dependencies among transactions; retry the transaction");
  s->free_hint = slot_from;       // the record is applied next
  return 0;
}

// Returns 0 once the transaction is durable in the log, or -1 if nothing was
// changed.  The caller ends the transaction either way.  wal_only does not ask
// for a checkpoint, to keep the change out of main.db for a crash test.
int
tx_commit(struct database *db, struct transaction *tx, int wal_only)
{
  struct shm_state *s = db->shm;
  shared_lock(&s->lock);
  if(tx_check(s, tx) < 0 || build_record(db, tx) < 0){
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
    return fail("58030", "could not write the log");

  shared_lock(&s->lock);
  s->commits++;
  int request = !wal_only && !s->ckpt_requested &&
                s->seg_size[s->cur_seg] >= WAL_CHECKPOINT_BYTES;
  if(request)
    s->ckpt_requested = 1;
  shared_unlock(&s->lock);
  if(request)
    sync_signal(s->ckpt_sem, 1);
  if(wal_only)
    printf("mygres: WAL durable tx=%l lsn=%l operations=%d; "
           "DB pages not written\n", commit_record.txid, commit_record.lsn, commit_record.nops);
  return 0;
}
