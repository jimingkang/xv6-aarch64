int
raft_match(struct raft *r, uint64 prev_end, int prev_ok, const struct raft_entry *e,
           uint n, uint64 my_end, const uint32 *mine, uint *skip, uint64 *cut)
{
  if(prev_end > my_end || (prev_end > r->commit && !prev_ok))
    return -1;
  uint64 at = prev_end;
  uint i = 0;
  for(uint j = 0; j < n; at += e[j++].length)
    if(e[j].lsn != at)
      return -1;
  for(at = prev_end; i < n && at < my_end; i++){
    if(at >= r->commit && mine[i] != e[i].term)
      break;                      // ours is from a leader that did not last
    at += e[i].length;
  }
  if(at > my_end)
    return -1;
  *skip = i;
  *cut = i < n ? at : my_end;
  return 0;
}
