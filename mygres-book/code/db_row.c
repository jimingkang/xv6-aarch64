struct db_row {
  uint64 xmin;                    // transaction that wrote it
  uint64 key;
  uint32 table;
  uint32 checksum;                // of header and data
  uint16 length;                  // of data; see utils/value.c
  uint16 reserved;
  uchar data[];
};
