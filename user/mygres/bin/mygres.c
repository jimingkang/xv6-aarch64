#include "user/mygres/mygres.h"

// /bin/mygres: the server's entry point, the command line and a small shell.

// printf() has no signed 64-bit numbers.
static void
print_row(char *format, int key, int64 value, uint64 xmin)
{
  char line[128];
  format_text(line, sizeof(line), format, key, value, xmin);
  printf("%s\n", line);
}

static int
parse_key(char *text, int *key)
{
  int64 n;
  if(parse_int(text, strlen(text), &n) < 0 || n != (int)n)
    return -1;
  *key = n;
  return 0;
}

static int
parse_value(char *text, int64 *value)
{
  return parse_int(text, strlen(text), value);
}

// Transactions of the shell are collected here and sent at COMMIT.
struct batch {
  int active;
  uint nops;
  struct ipc_op ops[IPC_MAX_OPS];
};

static int
batch_add(struct batch *b, uint32 type, int key, int64 value)
{
  uint i = 0;
  while(i < b->nops && b->ops[i].key != key)
    i++;
  if(i == IPC_MAX_OPS)
    return -1;
  if(i == b->nops)
    b->nops++;
  b->ops[i].type = type;
  b->ops[i].key = key;
  b->ops[i].value = value;
  return 0;
}

static int
split_words(char *line, char **words, int max)
{
  int n = 0;
  char *p = line;
  while(*p && n < max){
    while(*p == ' ' || *p == '\t' || *p == '\r' || *p == '\n')
      *p++ = 0;
    if(!*p)
      break;
    words[n++] = p;
    while(*p && *p != ' ' && *p != '\t' && *p != '\r' && *p != '\n')
      p++;
  }
  if(*p)
    *p = 0;
  return n;
}

static void
shell_help(void)
{
  printf("BEGIN                         start transaction\n");
  printf("PUT key value                 stage/commit an indexed row\n");
  printf("GET key                       index lookup\n");
  printf("DELETE key                    stage/commit a tombstone\n");
  printf("COMMIT | ROLLBACK             finish transaction\n");
  printf("SCAN | CHECK | STATS          inspect database\n");
  printf("CHECKPOINT                    write dirty pages, empty the WAL\n");
  printf("QUIT                          leave shell\n");
}

static int
submit_transaction(struct ipc_client *client, struct batch *tx,
                   int wal_only, struct ipc_response *response)
{
  struct ipc_request request;
  memset(&request, 0, sizeof(request));
  request.command = wal_only ? IPC_PREPARE : IPC_COMMIT;
  request.nops = tx->nops;
  for(uint i = 0; i < tx->nops; i++)
    request.ops[i] = tx->ops[i];
  if(ipc_submit(client, &request, response) < 0)
    return -1;
  tx->active = 0;
  return response->status;
}

static int
submit_one(struct ipc_client *client, uint32 type, int key, int64 value,
           int wal_only, struct ipc_response *response)
{
  struct batch tx;
  memset(&tx, 0, sizeof(tx));
  tx.active = 1;
  if(batch_add(&tx, type, key, value) < 0)
    return -1;
  return submit_transaction(client, &tx, wal_only, response);
}

static int
submit_simple(struct ipc_client *client, uint32 command,
              struct ipc_response *response)
{
  struct ipc_request request;
  memset(&request, 0, sizeof(request));
  request.command = command;
  return ipc_submit(client, &request, response) < 0 ? -1 : response->status;
}

static int
submit_get(struct ipc_client *client, int key,
           struct ipc_response *response)
{
  struct ipc_request request;
  memset(&request, 0, sizeof(request));
  request.command = IPC_GET;
  request.key = key;
  return ipc_submit(client, &request, response) < 0 ? -1 : response->status;
}

static int
run_shell(struct ipc_client *client)
{
  char line[160];
  char *word[4];
  struct batch tx;
  memset(&tx, 0, sizeof(tx));
  printf("mygres shell for the table kv; use an SQL client on port 5432 "
         "for everything else\n");
  shell_help();

  for(;;){
    printf(tx.active ? "mygres=*# " : "mygres=# ");
    if(gets(line, sizeof(line)) == 0)
      break;
    int n = split_words(line, word, 4);
    if(n == 0)
      continue;
    if(strcmp(word[0], "BEGIN") == 0 || strcmp(word[0], "begin") == 0){
      if(tx.active)
        printf("ERROR: transaction already active\n");
      else if(n > 1)
        printf("ERROR: isolation levels need an SQL client\n");
      else {
        memset(&tx, 0, sizeof(tx));
        tx.active = 1;
        printf("BEGIN\n");
      }
    } else if(strcmp(word[0], "COMMIT") == 0 || strcmp(word[0], "commit") == 0){
      if(!tx.active)
        printf("ERROR: no active transaction\n");
      else {
        struct ipc_response response;
        if(submit_transaction(client, &tx, 0, &response) == 0)
        printf("COMMIT\n");
        else
          printf("ERROR: commit failed\n");
      }
    } else if(strcmp(word[0], "ROLLBACK") == 0 || strcmp(word[0], "rollback") == 0){
      if(!tx.active)
        printf("ERROR: no active transaction\n");
      else {
        memset(&tx, 0, sizeof(tx));
        printf("ROLLBACK\n");
      }
    } else if((strcmp(word[0], "PUT") == 0 || strcmp(word[0], "put") == 0) && n == 3){
      int key;
      int64 value;
      if(parse_key(word[1], &key) < 0 ||
         parse_value(word[2], &value) < 0)
        printf("ERROR: PUT expects an integer key and integer value\n");
      else if(tx.active){
        if(batch_add(&tx, OP_PUT, key, value) < 0)
          printf("ERROR: transaction has too many operations\n");
        else
          printf("PUT 1\n");
      } else {
        struct ipc_response response;
        if(submit_one(client, OP_PUT, key, value, 0, &response) == 0)
          printf("PUT 1\n");
        else
          printf("ERROR: PUT failed\n");
      }
    } else if((strcmp(word[0], "DELETE") == 0 || strcmp(word[0], "delete") == 0) && n == 2){
      int key;
      if(parse_key(word[1], &key) < 0)
        printf("ERROR: DELETE expects an integer key\n");
      else if(tx.active){
        if(batch_add(&tx, OP_DELETE, key, 0) < 0)
          printf("ERROR: transaction has too many operations\n");
        else
          printf("DELETE staged\n");
      } else {
        struct ipc_response response;
        if(submit_one(client, OP_DELETE, key, 0, 0, &response) == 0)
          printf("DELETE\n");
        else
          printf("ERROR: DELETE failed\n");
      }
    } else if((strcmp(word[0], "GET") == 0 || strcmp(word[0], "get") == 0) && n == 2){
      int key;
      int64 value;
      uint64 xmin;
      if(parse_key(word[1], &key) < 0)
        printf("ERROR: GET expects an integer key\n");
      else {
        int r = 1, staged = 0;
        if(tx.active)
          for(int i = (int)tx.nops - 1; i >= 0; i--)
            if(tx.ops[i].key == key){
              staged = 1;
              r = tx.ops[i].type == OP_DELETE ? 1 : 0;
              value = tx.ops[i].value;
              xmin = 0;       // uncommitted row has no server txid yet
              break;
            }
        if(!staged){
          struct ipc_response response;
          r = submit_get(client, key, &response);
          value = response.value;
          xmin = response.row_txid;
        }
        if(r == 0)
          print_row(" key | value | xmin\n %d | %l | %l\n(1 row)", key, value, xmin);
        else
          printf("(0 rows)\n");
      }
    } else if(strcmp(word[0], "SCAN") == 0 || strcmp(word[0], "scan") == 0){
      struct ipc_response response;
      submit_simple(client, IPC_SCAN, &response);
    } else if(strcmp(word[0], "CHECK") == 0 || strcmp(word[0], "check") == 0){
      struct ipc_response response;
      submit_simple(client, IPC_CHECK, &response);
    } else if(strcmp(word[0], "STATS") == 0 || strcmp(word[0], "stats") == 0){
      struct ipc_response response;
      if(submit_simple(client, IPC_STATS, &response) < 0){
        printf("ERROR: STATS failed\n");
        continue;
      }
      printf("txid=%l rows=%l commits=%l recoveries=%l index-hit=%l miss=%l "
             "checkpoints=%l wal-flushes=%l wal-lsn=%l checkpoint-lsn=%l "
             "compactions=%l descents=%l\n",
             response.txid, response.rows, response.commits,
             response.recoveries, response.index_hits,
             response.index_misses, response.checkpoints,
             response.wal_flushes, response.next_lsn, response.checkpoint_lsn,
             response.compactions, response.index_descents);
    } else if(strcmp(word[0], "CHECKPOINT") == 0 ||
              strcmp(word[0], "checkpoint") == 0){
      struct ipc_response response;
      if(submit_simple(client, IPC_CHECKPOINT, &response) == 0)
        printf("CHECKPOINT\n");
      else
        printf("ERROR: CHECKPOINT failed\n");
    } else if(strcmp(word[0], "HELP") == 0 || strcmp(word[0], "help") == 0){
      shell_help();
    } else if(strcmp(word[0], "QUIT") == 0 || strcmp(word[0], "quit") == 0 ||
              strcmp(word[0], "\\q") == 0){
      if(tx.active)
        printf("ROLLBACK (shell closed with active transaction)\n");
      return 0;
    } else {
      printf("ERROR: unknown command; type HELP\n");
    }
  }
  return 0;
}

static int
stress_database(struct ipc_client *client, uint workers, uint operations)
{
  if(workers == 0 || workers > 8 || operations == 0)
    return -1;
  uint64 start = clock_us();
  for(uint w = 0; w < workers; w++){
    int pid = fork();
    if(pid < 0)
      return -1;
    if(pid == 0){
      client->next_request = ((uint64)(uint32)getpid()) << 32;
      for(uint i = 0; i < operations; i++){
        int key = (w * operations + i) % 16384;
        int64 value = (uint64)w * 1000000UL + i;
        struct ipc_response response;
        if(submit_one(client, OP_PUT, key, value, 0, &response) < 0)
          exit(1);
        if((i & 31U) == 0){
          if(submit_get(client, key, &response) != 0 ||
             response.value != value)
            exit(1);
        }
      }
      exit(0);
    }
  }
  int failed = 0;
  for(uint w = 0; w < workers; w++){
    int status = 0;
    wait(&status);
    if(status != 0)
      failed = 1;
  }
  uint64 elapsed = clock_us() - start;
  printf("mygres: stress workers=%d commits=%d elapsed=%l us %s\n",
         workers, workers * operations, elapsed, failed ? "FAIL" : "PASS");
  if(failed)
    return -1;
  struct ipc_response response;
  return submit_simple(client, IPC_CHECK, &response);
}

// Works with and without a running server: every login reads the file again.
static int
change_password(char *user)
{
  static char password[128];
  printf("new password for %s: ", user);
  if(gets(password, sizeof(password)) == 0)
    return -1;
  for(uint i = 0; password[i]; i++)
    if(password[i] == '\n' || password[i] == '\r')
      password[i] = 0;
  if(auth_set_password(user, password) < 0)
    return -1;
  printf("mygres: SQL clients now have to log in\n");
  return 0;
}

static void
usage(void)
{
  printf("usage: mygres init|server [WORKERS]|status|shell\n");
  printf("              put KEY VALUE|get KEY|delete KEY|scan\n");
  printf("              check|stats|checkpoint|recover|prepare KEY VALUE\n");
  printf("              passwd USER|dropuser USER|trace on|off\n");
  printf("              cluster [NODE HOST:PORT HOST:PORT ...]\n");
  printf("              stress [WORKERS [TRANSACTIONS_PER_WORKER]]\n");
}

int
main(int argc, char **argv)
{
  if(argc < 2){
    usage();
    exit(1);
  }
  if(strcmp(argv[1], "init") == 0)
    exit(initialize_database() < 0);
  if(strcmp(argv[1], "server") == 0){
    uint workers = argc >= 3 ? atoi(argv[2]) : MAX_WORKERS;
    exit(run_postmaster(workers) < 0);
  }

  if(strcmp(argv[1], "passwd") == 0 && argc == 3)
    exit(change_password(argv[2]) < 0);
  if(strcmp(argv[1], "dropuser") == 0 && argc == 3)
    exit(auth_drop_user(argv[2]) < 0);
  if(strcmp(argv[1], "cluster") == 0 && argc > 3){
    if(cluster_configure(atoi(argv[2]), argc - 3, argv + 3) < 0){
      printf("mygres: cluster NODE HOST:PORT ...: NODE counts the addresses "
             "from 0\n");
      exit(1);
    }
    printf("mygres: this is node %d of %d; start the server on every node\n",
           atoi(argv[2]), argc - 3);
    exit(0);
  }

  struct ipc_client client;
  if(ipc_attach(&client) < 0)
    exit(1);

  int r = -1;
  struct ipc_response response;
  if(strcmp(argv[1], "status") == 0){
    r = submit_simple(&client, IPC_PING, &response);
    if(r == 0)
      printf("mygres: postmaster pid=%d checkpointer pid=%d workers=%d ready\n",
             client.state->postmaster_pid, client.state->checkpointer_pid,
             client.state->nworkers);
  } else if(strcmp(argv[1], "shell") == 0)
    r = run_shell(&client);
  else if(strcmp(argv[1], "put") == 0 && argc == 4){
    int key;
      int64 value;
    if(parse_key(argv[2], &key) == 0 &&
       parse_value(argv[3], &value) == 0)
      r = submit_one(&client, OP_PUT, key, value, 0, &response);
  } else if(strcmp(argv[1], "get") == 0 && argc == 3){
    int key;
    if(parse_key(argv[2], &key) == 0){
      r = submit_get(&client, key, &response);
      if(r == 0)
        print_row("mygres: key=%d value=%l xmin=%l", key, response.value,
                  response.row_txid);
      else if(r == 1)
        printf("mygres: key=%d not found\n", key);
    }
  } else if(strcmp(argv[1], "delete") == 0 && argc == 3){
    int key;
    if(parse_key(argv[2], &key) == 0)
      r = submit_one(&client, OP_DELETE, key, 0, 0, &response);
  } else if(strcmp(argv[1], "scan") == 0)
    r = submit_simple(&client, IPC_SCAN, &response);
  else if(strcmp(argv[1], "cluster") == 0){
    char *role[] = { "standby", "candidate", "primary" };
    r = submit_simple(&client, IPC_STATS, &response);
    if(r == 0 && response.nodes == 0)
      printf("mygres: not a cluster\n");
    else if(r == 0)
      printf("mygres: node %d of %d is %s, term=%l primary=%d applied-lsn=%l "
             "commit-lsn=%l log-end=%l\n", response.node, response.nodes,
             role[response.role], response.term, response.leader,
             response.next_lsn, response.commit_lsn, response.flushed_lsn);
  } else if(strcmp(argv[1], "check") == 0)
    r = submit_simple(&client, IPC_CHECK, &response);
  else if(strcmp(argv[1], "stats") == 0){
    r = submit_simple(&client, IPC_STATS, &response);
    if(r == 0)
      printf("mygres: txid=%l rows=%l commits=%l recoveries=%l index-hit=%l miss=%l "
             "checkpoints=%l wal-flushes=%l wal-lsn=%l checkpoint-lsn=%l "
             "compactions=%l descents=%l\n",
             response.txid, response.rows, response.commits,
             response.recoveries, response.index_hits,
             response.index_misses, response.checkpoints,
             response.wal_flushes, response.next_lsn, response.checkpoint_lsn,
             response.compactions, response.index_descents);
  } else if(strcmp(argv[1], "trace") == 0 && argc == 3 &&
            (strcmp(argv[2], "on") == 0 || strcmp(argv[2], "off") == 0)){
    struct ipc_request request = { IPC_TRACE };
    request.key = strcmp(argv[2], "on") == 0;
    r = ipc_submit(&client, &request, &response) < 0 ? -1 : response.status;
    if(r == 0)
      printf("mygres: trace is %s\n", argv[2]);
  } else if(strcmp(argv[1], "checkpoint") == 0){
    r = submit_simple(&client, IPC_CHECKPOINT, &response);
  } else if(strcmp(argv[1], "recover") == 0){
    r = submit_simple(&client, IPC_RECOVER, &response);
  } else if(strcmp(argv[1], "prepare") == 0 && argc == 4){
    int key;
      int64 value;
    if(parse_key(argv[2], &key) == 0 &&
       parse_value(argv[3], &value) == 0)
      r = submit_one(&client, OP_PUT, key, value, 1, &response);
  } else if(strcmp(argv[1], "stress") == 0){
    uint workers = argc >= 3 ? atoi(argv[2]) : 4;
    uint operations = argc >= 4 ? atoi(argv[3]) : 50;
    r = stress_database(&client, workers, operations);
  } else {
    usage();
  }

  ipc_detach(&client);
  exit(r < 0);
}
