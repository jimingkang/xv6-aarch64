struct slot {
  uint16 offset;                  // of the row in the page; 0: not in use
  uint16 length;                  // of the row, with its header
};

struct page_header {
  uint64 lsn;                     // the last record that changed the page
  uint16 free_start;
  uint16 free_end;
  uint16 slot_count;              // the last one is in use
  uint16 tuple_count;             // slots in use
};

union page {
  struct {
    struct page_header header;
    struct slot slots[];
  };
  uchar bytes[PAGE_SIZE];
};
