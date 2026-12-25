int
xj_commit(void)
{
  uint32 count = xj.count;
  if(!xj_active())
    return 0;
  if(xj.failed){
    xj_abort();
    return -1;
  }
  xj.active = 0;
  xj.count = 0;
  if(count == 0)
    return sdflush();          // data-only operation: still a durability point

  uint32 seq = ++xj.seq;
  memset(xj.desc, 0, XJ_DESC * XJ_SECTOR);
  xj.desc[0] = XJ_DMAGIC;
  xj.desc[1] = seq;
  xj.desc[2] = count;
  for(uint32 i = 0; i < count; i++)
    xj.desc[4 + i] = xj.lba[i];
  uint32 sum = txsum(count);

  // 1. descriptor and payload; this flush also orders earlier data writes.
  for(uint32 i = 0; i < XJ_DESC; i++)
    if(log_rw(i, (uchar*)xj.desc + i * XJ_SECTOR, 1) < 0)
      goto fail;
  for(uint32 i = 0; i < count; i++)
    if(log_rw(XJ_DESC + i, slot(i), 1) < 0)
      goto fail;
  if(sdflush() < 0)
    goto fail;
  // 2. commit record: the transaction is durable once this sector is.
  make_commit(seq, count, sum);
  if(log_rw(XJ_DESC + XJ_CAP, xj.commit, 1) < 0 || sdflush() < 0){
    // The record may have reached the card even so.  Remove it, or a crash
    // would replay a transaction whose caller was told that it failed.
    xj.pending = XJ_RETIRE;
    if(settle() < 0)
      printf("xjournal: commit of seq=%d has an unknown result; "
             "writes are blocked until its record can be cleared\n", seq);
    goto fail;
  }
  // 3./4. checkpoint and retire.  The transaction is durable whatever happens
  // here; unfinished work is retried by xj_begin(), or replayed at next boot.
  xj.pending = XJ_CHECKPOINT;
  xj.count = count;
  if(settle() < 0)
    printf("xjournal: checkpoint of seq=%d incomplete; "
           "writes are blocked until it succeeds\n", seq);
  return 0;

fail:
  printf("xjournal: commit of seq=%d failed\n", seq);
  return -1;
}
