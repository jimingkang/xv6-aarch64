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
