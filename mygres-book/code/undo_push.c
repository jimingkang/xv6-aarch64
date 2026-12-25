void
undo_push(struct shm_state *s, struct db_row *row, uint64 xmax)
{
  uint64 oldest = s->durable_txid;
  for(uint i = 0; i < MAX_BACKENDS; i++)
    if(s->snapshots[i] && s->snapshots[i] - 1 < oldest)
      oldest = s->snapshots[i] - 1;
  // Versions that ended before the oldest snapshot are of no use to anybody.
  while(s->undo_tail < s->undo_head &&
        s->undo[s->undo_tail % UNDO_ROWS].xmax <= oldest)
    s->undo_tail++;
  if(s->undo_head - s->undo_tail == UNDO_ROWS){
    s->undo_lost = s->undo[s->undo_tail % UNDO_ROWS].xmax;
    s->undo_tail++;
  }
  struct undo_row *u = &s->undo[s->undo_head++ % UNDO_ROWS];
  u->row = *row;
  u->xmax = xmax;
}
