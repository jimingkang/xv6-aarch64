int
raft_other_term(struct raft *r, uint64 term, uint64 now)
{
  if(term <= r->term)
    return 0;
  int out = RAFT_STORE | (r->role == RAFT_LEADER ? RAFT_RESIGNED : 0);
  if(r->role == RAFT_LEADER)
    raft_wait(r, now);
  r->term = term;
  r->voted_for = -1;
  r->role = RAFT_FOLLOWER;
  r->leader = -1;
  r->prevote = r->votes = r->asked = 0;
  return out;
}
