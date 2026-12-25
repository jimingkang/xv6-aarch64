int
btree_write(uint file, struct bt_meta *index, struct bt_page *pages,
            uchar *selected, uint64 lsn)
{
  static uchar sector[512];
  struct bt_meta meta = *index;
  int fd = open(index_path(file), O_CREATE | O_RDWR);
  if(fd < 0)
    return -1;
  memset(sector, 0, sizeof(sector));
  int ok = pwrite(fd, sector, sizeof(sector), 0) == sizeof(sector) &&
           fsync(fd) == 0;
  for(uint i = 1; ok && i < meta.npages; i++){
    if(!selected[i])
      continue;
    pages[i].checksum = 0;
    pages[i].checksum = hash_bytes(&pages[i], PAGE_SIZE);
    ok = pwrite(fd, &pages[i], PAGE_SIZE, (uint64)i * PAGE_SIZE) == PAGE_SIZE;
  }
  meta.magic = IDX_MAGIC;
  meta.lsn = lsn;
  meta.checksum = meta_checksum(&meta);
  memmove(sector, &meta, sizeof(meta));
  ok = ok && fsync(fd) == 0 &&
       pwrite(fd, sector, sizeof(sector), 0) == sizeof(sector) &&
       fsync(fd) == 0;
  close(fd);
  return ok ? 0 : -1;
}
