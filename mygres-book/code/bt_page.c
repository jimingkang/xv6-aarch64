struct bt_item {
  uint64 key;
  uint32 table;
  uint32 ptr;
};

struct bt_page {
  uint32 nitems;
  uint32 leaf;
  uint32 checksum;
  uint32 next_free;
  struct bt_item items[BT_FANOUT];
};
