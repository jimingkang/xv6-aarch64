struct bt_key {
  uint32 table;
  uint32 column;
  uint64 key;
  uint64 sub;
};

struct bt_item {
  uint64 key;
  uint64 sub;
  uint32 table;
  uint32 ptr;
};

struct bt_page {
  uint32 nitems;
  uint32 leaf;
  uint32 checksum;
  uint32 next;                    // leaf: the one to its right; free page: the
                                  // next free one; 0: none
  struct bt_item items[BT_FANOUT];
};
