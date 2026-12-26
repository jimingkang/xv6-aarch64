int
raft_vote_request(struct raft *r, uint from, uint64 term, int prevote,
                  uint64 last_end, uint32 last_term, uint64 my_end,
                  uint32 my_last_term, uint64 now)
{
  // Only a log that has every committed record may win: at least as new as
  // that of a majority.
  int fresh = last_term > my_last_term ||
              (last_term == my_last_term && last_end >= my_end);
  if(prevote){
    int leaderless = r->role != RAFT_LEADER &&
                     (r->leader < 0 ||
                      raft_since(now, r->heard[r->leader]) >= r->election_us);
    return term > r->term && fresh && leaderless ? RAFT_GRANT : 0;
  }
  int out = raft_other_term(r, term, now);
  if(term < r->term || !fresh || (r->voted_for >= 0 && r->voted_for != (int)from))
    return out;
  if(r->voted_for != (int)from){
    r->voted_for = from;
    out |= RAFT_STORE;
  }
  raft_wait(r, now);
  return out | RAFT_GRANT;
}
