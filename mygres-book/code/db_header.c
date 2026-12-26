struct db_header {
  uint32 magic;
  uint32 version;
  uint32 page_size;
  uint32 heap_pages;
  uint64 txid;
  uint64 nrows;
  uint64 checkpoint_lsn;          // pages contain every record below this LSN
  uint32 checksum;
  uint32 term;                    // cluster: of the last record below that LSN
  uchar pad[PAGE_SIZE - 48];
};
