struct staged_op {
  uint32 type;
  uint32 reserved;
  struct db_row row;
};

struct staged_tx {
  uint32 nops;
  uint32 reserved;
  struct staged_op ops[MAX_TX_OPS];
};
