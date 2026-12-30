int
wal_compact(struct shm_state *s, uint page)
{
  struct wal_record *w = &wal_buffer;     // otherwise for reading the log
  struct wal_op *op = (struct wal_op *)w->ops;
  if(s->buf_used[s->active_buf] + WAL_PAGE_SIZE +
     MAX_BACKENDS * sizeof(struct wal_record) > WAL_BUFFER_SIZE)
    return -1;
  page_compact(s, page);
  memset(w, 0, WAL_PAGE_SIZE - PAGE_SIZE);
  w->length = WAL_PAGE_SIZE;
  w->txid = s->db_txid;
  w->target_count = s->nrows;
  w->nops = 1;
  op->type = OP_PAGE;
  op->old = NO_TID;
  op->tid = TID(page, 0);
  memmove(&op->row, &s->pages[page], PAGE_SIZE);
  wal_queue(s, w);
  s->compactions++;
  return 0;
}
