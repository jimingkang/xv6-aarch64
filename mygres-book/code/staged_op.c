struct staged_op {
  uint32 type;
  uint32 table;
  uint32 column;                  // 0: the row; else as in struct bt_key
  uint32 offset;                  // OP_PUT: of the new row in data
  uint64 key;
  uint32 room;                    // bytes there
  uint32 reserved;
};

struct staged_tx {
  uint32 nops;
  uint32 used;                    // bytes of data
  struct staged_op ops[MAX_STAGED];
  uchar data[STAGED_BYTES];
};
