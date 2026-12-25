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
