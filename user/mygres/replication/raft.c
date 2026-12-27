#include "user/mygres/raft.h"

// Raft (Ongaro and Ousterhout, 2014) as plain rules on struct raft.  Nothing
// here reads a clock, a file or the network, so tools/mygres/raftsim.c can run
// it through thousands of lost messages and crashes in a second.  The caller
// holds the lock that protects the struct, stores term and vote when told to
// (RAFT_STORE), and moves the messages.
//
// Besides the paper: a candidate first asks whether it would win (pre-vote), so
// that a node that was cut off does not disturb the others when it returns; and
// a leader that hears no majority for an election timeout gives up, so that it
// does not go on answering with old data.

static uint64
raft_random(struct raft *r)
{
  r->seed ^= r->seed << 13;
  r->seed ^= r->seed >> 7;
  r->seed ^= r->seed << 17;
  return r->seed;
}

static void
raft_wait(struct raft *r, uint64 now)
{
  r->deadline = now + r->election_us + raft_random(r) % r->election_us;
}

// Time since `then`.  The callers read the clock before they get the lock, so a
// time that another process stored may be later than now.
static uint64
raft_since(uint64 now, uint64 then)
{
  return now > then ? now - then : 0;
}

static uint
raft_count(uint32 bits)
{
  uint n = 0;
  for(; bits; bits &= bits - 1)
    n++;
  return n;
}

static uint
raft_majority(struct raft *r)
{
  return r->nnodes / 2 + 1;
}

void
raft_init(struct raft *r, uint self, uint nnodes, uint64 term, int voted_for,
          uint64 commit, uint64 now, uint64 election_us, uint64 seed)
{
  for(uint i = 0; i < sizeof(*r); i++)
    ((uchar *)r)[i] = 0;
  r->self = self;
  r->nnodes = nnodes;
  r->term = term;
  r->voted_for = voted_for;
  r->leader = -1;
  r->commit = commit;
  r->election_us = election_us;
  r->seed = seed * 0x9e3779b97f4a7c15UL + self + 1;
  raft_wait(r, now);
}

// A message of another term.  A higher one is adopted, and ends whatever this
// node was doing in its own.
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

// Become a candidate of the next term for good.
static int
raft_campaign(struct raft *r, uint64 now)
{
  r->term++;
  r->voted_for = r->self;
  r->role = RAFT_CANDIDATE;
  r->leader = -1;
  r->prevote = 0;
  r->votes = 1U << r->self;
  r->asked = 0;
  raft_wait(r, now);
  return RAFT_STORE | (r->nnodes == 1 ? RAFT_LEAD : RAFT_ASK);
}

// Call this a few times per heartbeat.
int
raft_tick(struct raft *r, uint64 now)
{
  if(r->role == RAFT_LEADER){
    uint alive = 1;
    for(uint i = 0; i < r->nnodes; i++)
      if(i != r->self && raft_since(now, r->heard[i]) < r->election_us)
        alive++;
    if(alive >= raft_majority(r))
      return 0;
    r->role = RAFT_FOLLOWER;
    r->leader = -1;
    raft_wait(r, now);
    return RAFT_RESIGNED;
  }
  if(now < r->deadline)
    return 0;
  if(r->nnodes == 1)
    return raft_campaign(r, now);
  raft_wait(r, now);
  r->role = RAFT_CANDIDATE;
  r->leader = -1;
  r->prevote = 1;
  r->votes = 1U << r->self;
  r->asked = 0;
  return RAFT_ASK;
}

// A candidate's log ends with a record of last_term at last_end.  With prevote
// it asks what this node would answer to `term`, and nothing changes here.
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

// The answer to a request of ours.  A refusal carries the other node's term; a
// yes carries the term that was asked for.
int
raft_vote_reply(struct raft *r, uint from, uint64 term, int prevote, int granted,
                uint64 now)
{
  if(!granted)
    return raft_other_term(r, term, now);
  if(r->role != RAFT_CANDIDATE || (uint)prevote != r->prevote ||
     term != r->term + (prevote ? 1 : 0))
    return 0;                     // of an earlier round
  r->votes |= 1U << from;
  if(raft_count(r->votes) < raft_majority(r))
    return 0;
  return prevote ? raft_campaign(r, now) : RAFT_LEAD;
}

// After RAFT_LEAD.  The log ends at my_end with a record of my_last_term.  The
// caller then appends a record of the new term: only that commits the older
// ones (section 5.4.2 of the paper).
void
raft_lead(struct raft *r, uint64 my_end, uint32 my_last_term, uint64 now)
{
  r->role = RAFT_LEADER;
  r->leader = r->self;
  r->term_start = my_end;
  for(uint i = 0; i < r->nnodes; i++){
    r->next[i] = my_end;
    r->next_term[i] = my_last_term;
    r->match[i] = 0;
    r->waiting[i] = 0;
    r->probe[i] = 0;
    r->sent[i] = 0;
    r->sent_commit[i] = 0;
    r->heard[i] = now;
  }
}

// A node of our term says that it is there.  A standby that waits for its card
// answers no records meanwhile, and that silence is not a lost majority.
void
raft_alive(struct raft *r, uint from, uint64 term, uint64 now)
{
  if(r->role == RAFT_LEADER && term == r->term)
    r->heard[from] = now;
}

// Records or a heartbeat from a leader.  With RAFT_OK the caller goes on with
// raft_match(); else it answers with its term so that the sender gives up.
int
raft_append(struct raft *r, uint from, uint64 term, uint64 now)
{
  int out = raft_other_term(r, term, now);
  if(term < r->term || r->role == RAFT_LEADER)
    return out;
  r->role = RAFT_FOLLOWER;
  r->leader = from;
  r->prevote = r->votes = r->asked = 0;
  r->heard[from] = now;
  raft_wait(r, now);
  return out | RAFT_OK;
}

// Compare the leader's records with the own log, which ends at my_end.  They
// follow the leader's record that ends at prev_end; prev_ok says that the own
// log has a record of the same term ending there.  mine[i] is the term of the
// own record that starts where the leader's record i does, or RAFT_NO_TERM.
//
// Two logs that have a record of the same term at the same place are equal up
// to it, and all logs are equal below commit.  -1: the logs differ at prev_end
// already; the leader has to try further back.  Else the first *skip records
// are in the own log, and it must be cut at *cut before the others are appended
// (*cut == my_end: nothing is cut).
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

// The follower's log now equals the leader's below end.
int
raft_follower_commit(struct raft *r, uint64 leader_commit, uint64 end)
{
  uint64 commit = leader_commit < end ? leader_commit : end;
  if(commit <= r->commit)
    return 0;
  r->commit = commit;
  return RAFT_COMMIT;
}

// Leader: is it time to send to a node?  New records go at once, and so does a
// commit that has moved, so that a query on a standby sees what was just
// committed; without either, a heartbeat keeps the node from starting an
// election; a lost message is sent again.
int
raft_send_due(struct raft *r, uint peer, uint64 my_end, uint64 now)
{
  uint64 since = raft_since(now, r->sent[peer]);
  if(r->role != RAFT_LEADER)
    return 0;
  if(r->waiting[peer])
    return since >= r->election_us / 2;
  return r->probe[peer] || r->next[peer] < my_end || r->sent[peer] == 0 ||
         r->commit > r->sent_commit[peer] || since >= r->election_us / 5;
}

// Records up to end, the last one of end_term, have left for a node.
void
raft_sent(struct raft *r, uint peer, uint64 end, uint32 end_term, uint64 now)
{
  r->sent[peer] = now ? now : 1;
  r->sent_end[peer] = end;
  r->sent_term[peer] = end_term;
  r->sent_commit[peer] = r->commit;
  r->waiting[peer] = 1;
}

// Leader: a record is committed once a majority has it, counting ourselves up
// to my_end, and once a record of this term is among them.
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

// A node's answer: its log equals ours below end; or it differs where our
// records were to follow, and ends at end with a record of last_term.  Then the
// caller looks into the own log for where to go on, and says so with
// raft_reposition().
int
raft_append_reply(struct raft *r, uint from, uint64 term, int ok, uint64 end,
                  uint32 last_term, uint64 my_end, uint64 now)
{
  int out = raft_other_term(r, term, now);
  if(r->role != RAFT_LEADER || term != r->term)
    return out;
  r->heard[from] = now;
  if(ok){
    if(end > r->match[from])
      r->match[from] = end;
    if(end != r->sent_end[from])
      return out | raft_advance(r, my_end);   // to an earlier message
    r->next[from] = end;
    r->next_term[from] = r->sent_term[from];
  } else {
    r->probe[from] = 1;
    r->probe_end[from] = end;
    r->probe_term[from] = last_term;
  }
  r->waiting[from] = 0;
  return out | raft_advance(r, my_end);
}

// Leader: the next records for a node follow our record of `term` that ends at
// lsn.  After a refusal that is where the node's log ends, if ours has the same
// record there, and else the end of an earlier record of ours.
void
raft_reposition(struct raft *r, uint peer, uint64 lsn, uint32 term)
{
  r->probe[peer] = 0;
  r->next[peer] = lsn;
  r->next_term[peer] = term;
}

// A majority voted for this node, which has not taken over yet.
int
raft_won(struct raft *r)
{
  return r->role == RAFT_CANDIDATE && !r->prevote &&
         raft_count(r->votes) >= raft_majority(r);
}

// A leader that cannot go on, for example because its disk fails.
int
raft_resign(struct raft *r, uint64 now)
{
  if(r->role != RAFT_LEADER)
    return 0;
  r->role = RAFT_FOLLOWER;
  r->leader = -1;
  raft_wait(r, now);
  return RAFT_RESIGNED;
}

// Leader: every node has the log below this, and it is committed.  Nobody needs
// to be sent anything older.
uint64
raft_everywhere(struct raft *r, uint64 my_end)
{
  uint64 n = r->commit < my_end ? r->commit : my_end;
  for(uint i = 0; i < r->nnodes; i++)
    if(i != r->self && r->match[i] < n)
      n = r->match[i];
  return r->role == RAFT_LEADER ? n : 0;
}
