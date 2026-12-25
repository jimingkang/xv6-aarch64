struct wal_op {
  uint32 type;
  uint32 slot;
  uint32 reserved[2];
  struct db_row row;
};

// One committed transaction.  Only the first `length` bytes are stored.  An LSN
// is a byte position in the endless logical log: it keeps growing when a
// checkpoint empties the file, and each record starts exactly where the
// previous one ended.
struct wal_record {
  uint32 magic;
  uint32 length;
  uint64 lsn;
  uint64 txid;
  uint64 target_count;            // live rows after this transaction
  uint32 nops;
  uint32 checksum;                // covers length bytes; proves completeness
  uint32 reserved[2];
  struct wal_op ops[MAX_TX_OPS];
};
