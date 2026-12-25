struct bt_meta {                  // page 0 of an index file
  uint32 magic;
  uint32 checksum;
  uint64 lsn;                     // the checkpoint this copy belongs to
  uint32 root;
  uint32 npages;                  // pages ever used, page 0 included
  uint32 free;                    // chain through next_free
  uint32 nfree;
  uint64 nitems;                  // rows
  uint64 nsecondary;              // entries of the other indexes
};
