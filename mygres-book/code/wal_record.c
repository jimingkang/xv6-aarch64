struct wal_op {
  uint32 type;
  uint32 old;                     // or NO_TID
  uint32 tid;                     // OP_PUT
  uint32 offset;                  // OP_PUT: in the page
  struct db_row row;              // OP_DELETE: without data
};

// One committed transaction.  Only the first `length` bytes are stored.  An LSN
// is a byte position in the endless logical log: it keeps growing when a
// checkpoint empties the file, and each record starts exactly where the
// previous one ended.  Operations follow each other at multiples of 16 bytes.
#define WAL_OP_SIZE(op) ROUND16(16 + ROW_SIZE(&(op)->row))
#define WAL_BODY        (STAGED_BYTES + MAX_TX_OPS * 64U)

struct wal_record {
  uint32 magic;
  uint32 length;
  uint64 lsn;
  uint64 txid;
  uint64 target_count;            // live rows after this transaction
  uint32 nops;
  uint32 checksum;                // covers length bytes; proves completeness
  uint32 term;                    // cluster: of the leader that wrote it; else 0
  uint32 prev_term;               // cluster: term of the record before this one
  uchar ops[WAL_BODY];
};
