struct db_header {
  uint32 magic;
  uint32 version;
  uint32 row_size;
  uint32 max_rows;
  uint64 txid;
  uint64 nrows;
  uint64 checkpoint_lsn;          // rows contain every record below this LSN
  uint32 checksum;
  uint32 reserved;
  uchar pad[PAGE_SIZE - 48];
};
