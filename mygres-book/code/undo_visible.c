struct db_row *
undo_visible(struct shm_state *s, uint64 n, uint64 snapshot)
{
  struct undo_row *u = &s->undo[n % UNDO_ROWS];
  return u->row.txid <= snapshot && snapshot < u->xmax ? &u->row : 0;
}
