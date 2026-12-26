#define RAFT_STORE     1          /* term or vote changed: store before sending */
#define RAFT_RESIGNED  2          /* this node was the leader until now */
#define RAFT_ASK       4          /* ask every other node for its vote */
#define RAFT_LEAD      8          /* elected: call raft_lead() */
#define RAFT_GRANT     16         /* the vote is granted */
#define RAFT_OK        32         /* the sender is the leader of this term */
#define RAFT_COMMIT    64         /* commit has moved */
