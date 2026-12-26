int
raft_advance(struct raft *r, uint64 my_end)
{
  uint64 v[RAFT_MAX_NODES];
  if(r->role != RAFT_LEADER)
    return 0;
  for(uint i = 0; i < r->nnodes; i++)
    v[i] = i == r->self ? my_end : r->match[i];
  for(uint i = 1; i < r->nnodes; i++)
    for(uint j = i; j > 0 && v[j] > v[j - 1]; j--){
      uint64 t = v[j];
      v[j] = v[j - 1];
      v[j - 1] = t;
    }
  uint64 n = v[raft_majority(r) - 1];
  if(n <= r->commit || n <= r->term_start)
    return 0;
  r->commit = n;
  return RAFT_COMMIT;
}
