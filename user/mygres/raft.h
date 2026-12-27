#ifndef MYGRES_RAFT_H
#define MYGRES_RAFT_H

#include <uapi/types.h>

// The rules of Raft, without any I/O: replication/raft.c.  A position in the
// log is an LSN, the byte at which a record starts or ends; the log matching of
// Raft's paper works on (index, term), here it is (LSN, term).

#define RAFT_MAX_NODES 5U

#define RAFT_FOLLOWER  0U
#define RAFT_CANDIDATE 1U
#define RAFT_LEADER    2U

// What a call tells its caller, as a set of bits.
#define RAFT_STORE     1          /* term or vote changed: store before sending */
#define RAFT_RESIGNED  2          /* this node was the leader until now */
#define RAFT_ASK       4          /* ask every other node for its vote */
#define RAFT_LEAD      8          /* elected: call raft_lead() */
#define RAFT_GRANT     16         /* the vote is granted */
#define RAFT_OK        32         /* the sender is the leader of this term */
#define RAFT_COMMIT    64         /* commit has moved */

struct raft {
  // These two survive a restart.  No message may leave before they are stored.
  uint64 term;
  int voted_for;                  // in this term, or -1

  uint32 self, nnodes;
  uint32 role;
  int leader;                     // of this term, or -1
  uint32 prevote;                 // candidate: asking before it raises the term
  uint32 votes;                   // bit per node that said yes
  uint32 asked;                   // bit per node the request went to
  uint32 reserved;
  uint64 commit;                  // every record below this LSN is committed
  uint64 term_start;              // leader: end of its log when it was elected
  uint64 next[RAFT_MAX_NODES];    // leader: where the next records for a node start
  uint64 match[RAFT_MAX_NODES];   // leader: the node's log equals ours below this
  uint32 next_term[RAFT_MAX_NODES]; // term of our record that ends at next[]
  uint32 waiting[RAFT_MAX_NODES]; // leader: an answer is outstanding
  uint64 sent[RAFT_MAX_NODES];    // leader: when the last records or heartbeat left
  uint64 sent_end[RAFT_MAX_NODES];  // and where they ended
  uint32 sent_term[RAFT_MAX_NODES]; // term of the record that ends there
  uint64 sent_commit[RAFT_MAX_NODES]; // and the commit that went with them
  uint64 heard[RAFT_MAX_NODES];   // when a node last spoke in this term
  uint32 probe[RAFT_MAX_NODES];   // leader: the node refused; its log ends at
  uint32 probe_term[RAFT_MAX_NODES];  // probe_end with a record of probe_term
  uint64 probe_end[RAFT_MAX_NODES];
  uint64 deadline;                // not leader: start an election at this time
  uint64 election_us;             // without a leader for 1 to 2 times this
  uint64 seed;
};

struct raft_entry {               // one record of a message
  uint64 lsn;
  uint32 length;
  uint32 term;
};
#define RAFT_NO_TERM (~0U)        /* no record starts there */

void raft_init(struct raft *r, uint self, uint nnodes, uint64 term, int voted_for,
               uint64 commit, uint64 now, uint64 election_us, uint64 seed);
int raft_tick(struct raft *r, uint64 now);
int raft_vote_request(struct raft *r, uint from, uint64 term, int prevote,
                      uint64 last_end, uint32 last_term, uint64 my_end,
                      uint32 my_last_term, uint64 now);
int raft_vote_reply(struct raft *r, uint from, uint64 term, int prevote,
                    int granted, uint64 now);
void raft_lead(struct raft *r, uint64 my_end, uint32 my_last_term, uint64 now);
int raft_append(struct raft *r, uint from, uint64 term, uint64 now);
int raft_match(struct raft *r, uint64 prev_end, int prev_ok,
               const struct raft_entry *e, uint n, uint64 my_end,
               const uint32 *mine, uint *skip, uint64 *cut);
int raft_follower_commit(struct raft *r, uint64 leader_commit, uint64 end);
int raft_send_due(struct raft *r, uint peer, uint64 my_end, uint64 now);
void raft_sent(struct raft *r, uint peer, uint64 end, uint32 end_term, uint64 now);
int raft_append_reply(struct raft *r, uint from, uint64 term, int ok, uint64 end,
                      uint32 last_term, uint64 my_end, uint64 now);
void raft_reposition(struct raft *r, uint peer, uint64 lsn, uint32 term);
void raft_alive(struct raft *r, uint from, uint64 term, uint64 now);
int raft_won(struct raft *r);
int raft_resign(struct raft *r, uint64 now);
uint64 raft_everywhere(struct raft *r, uint64 my_end);
int raft_advance(struct raft *r, uint64 my_end);
int raft_other_term(struct raft *r, uint64 term, uint64 now);

#endif
