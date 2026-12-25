int
write_checkpoint(struct db_row *rows, uchar *pages, struct bt_meta *index,
                 struct bt_page *index_pages, uchar *index_selected,
                 uint index_file, uint64 lsn, uint64 txid, uint64 nrows)
{
  int wrote = 0;
  int fd = open(DB_PATH, O_RDWR);
  if(fd < 0)
    return -1;
  for(uint i = 0; i < HEAP_PAGES; i++){
    if(!pages[i])
      continue;
    if(pwrite(fd, &rows[i * ROWS_PER_PAGE], PAGE_SIZE,
              heap_page_offset(i)) != PAGE_SIZE)
      goto fail;
    wrote = 1;
  }
  if(wrote && fsync(fd) < 0)
    goto fail;
  if(btree_write(index_file, index, index_pages, index_selected, lsn) < 0)
    goto fail;

  memset(&disk_header, 0, sizeof(disk_header));
  disk_header.magic = DB_MAGIC;
  disk_header.version = DB_VERSION;
  disk_header.row_size = sizeof(struct db_row);
  disk_header.max_rows = MAX_ROWS;
  disk_header.txid = txid;
  disk_header.nrows = nrows;
  disk_header.checkpoint_lsn = lsn;
  seal_header(&disk_header);
  if(pwrite(fd, &disk_header, sizeof(disk_header), 0) !=
       sizeof(disk_header) || fsync(fd) < 0)
    goto fail;
  close(fd);
  return 0;

fail:
  close(fd);
  return -1;
}
