void
undo_push(struct shm_state *s, struct db_row *row, uint64 xmax)
{
  uint64 oldest = s->durable_txid, lost = s->undo_lost;
  for(uint i = 0; i < MAX_BACKENDS; i++)
    if(s->snapshots[i] && s->snapshots[i] - 1 < oldest)
      oldest = s->snapshots[i] - 1;
  // Versions that ended before the oldest snapshot are of no use to anybody.
  while(s->undo_tail < s->undo_head && undo_at(s, s->undo_tail)->xmax <= oldest)
    undo_drop(s);
  s->undo_lost = lost;
  // An entry does not go around the end; the rest of the ring stays unused.
  uint size = ROUND16(16 + ROW_SIZE(row));
  uint rest = UNDO_BYTES - s->undo_head % UNDO_BYTES;
  if(rest < size)
    undo_add(s, rest);
  struct undo_row *u = undo_add(s, size);
  memmove(&u->row, row, ROW_SIZE(row));
  u->xmax = xmax;
}
