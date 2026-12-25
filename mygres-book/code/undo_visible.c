struct db_row *
undo_visible(struct shm_state *s, uint64 n, uint64 snapshot)
{
  struct undo_row *u = undo_at(s, n);
  return snapshot < u->xmax && u->row.xmin <= snapshot ? &u->row : 0;
}
