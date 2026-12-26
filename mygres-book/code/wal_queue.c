void
wal_queue(struct shm_state *s, struct wal_record *w)
{
  uint buf = s->active_buf;
  w->lsn = s->next_lsn;
  if(s->cluster.enabled)
    cluster_queued(s, w);
  seal_wal(w);
  memmove(s->wal_buf[buf] + s->buf_used[buf], w, w->length);
  s->buf_used[buf] += w->length;
  s->next_lsn += w->length;
  apply_record(s, w);
}
