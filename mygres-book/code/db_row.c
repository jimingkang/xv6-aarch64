struct db_row {
  uint32 state;
  uint32 table;
  uint64 key;
  uint64 txid;                    // transaction that wrote it (xmin)
  uint32 checksum;
  uint32 length;                  // of data; see utils/value.c
  uchar data[ROW_DATA];
};
