struct raft_file {                // RAFT_PATH: one sector
  uint32 magic;
  uint32 checksum;
  uint64 term;
  uint64 floor;
  int voted_for;
  uchar pad[512 - 28];
};
