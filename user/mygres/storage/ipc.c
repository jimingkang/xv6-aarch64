#include "user/mygres/mygres.h"

// Requests of local programs (mygres put, mygres shell ...).
//
// xv6 has no Unix-domain sockets, so one small named mapping serves as the
// meeting point.  It only has request slots and semaphores, no database pages.
// Semaphores put idle workers and clients to sleep.

static void
fill_stats(struct database *db, struct ipc_response *response)
{
  shared_lock(&db->shm->lock);
  response->txid = db->shm->db_txid;
  response->rows = db->shm->nrows;
  response->commits = db->shm->commits;
  response->recoveries = db->shm->recoveries;
  response->index_hits = db->shm->index_hits;
  response->index_misses = db->shm->index_misses;
  response->checkpoints = db->shm->checkpoints;
  response->wal_flushes = db->shm->wal_flushes;
  response->compactions = db->shm->compactions;
  response->index_descents = db->shm->index_descents;
  response->next_lsn = db->shm->next_lsn;
  response->checkpoint_lsn = db->shm->checkpoint_lsn;
  if(db->shm->cluster.enabled){
    struct cluster_state *c = &db->shm->cluster;
    response->nodes = c->file.nnodes;
    response->node = c->file.self;
    response->role = c->raft.role;
    response->leader = c->raft.leader;
    response->term = c->raft.term;
    response->commit_lsn = c->raft.commit;
    response->flushed_lsn = c->flushed_lsn;
  }
  shared_unlock(&db->shm->lock);
}

static void
process_request(struct database *db, struct ipc_request *request,
                struct ipc_response *response)
{
  memset(response, 0, sizeof(*response));
  response->status = -1;
  switch(request->command){
  case IPC_PING:
  case IPC_STATS:
    response->status = 0;
    break;
  case IPC_GET:
    response->key = request->key;
    response->status = kv_get(db, request->key, &response->value,
                              &response->row_txid);
    break;
  case IPC_COMMIT:
  case IPC_PREPARE:
    if(request->nops <= IPC_MAX_OPS)
      response->status = kv_commit(db, request->ops, request->nops,
                                   request->command == IPC_PREPARE);
    if(response->status < 0)
      printf("mygres: %s\n", last_error.message);
    break;
  case IPC_SCAN:
    response->status = kv_scan(db);
    break;
  case IPC_CHECK:
    response->status = ask_checkpointer(db, WAIT_CHECK);
    break;
  case IPC_TRACE:
    db->shm->trace = request->key;
    response->status = 0;
    break;
  case IPC_CHECKPOINT:
    response->status = ask_checkpointer(db, WAIT_CHECKPOINT);
    break;
  case IPC_RECOVER:
    response->status = ask_checkpointer(db, WAIT_RECOVER);
    if(response->status == 0)
      response->status = ask_checkpointer(db, WAIT_CHECK);
    break;
  }
  preset();
  fill_stats(db, response);
}

struct ipc_state *
ipc_create(uint workers)
{
  int fd;
  struct ipc_state *ipc;

  fd = open(IPC_PATH, O_CREATE | O_RDWR | O_TRUNC);
  if(fd < 0 || ftruncate(fd, PAGE_SIZE) < 0){
    if(fd >= 0)
      close(fd);
    return 0;
  }
  ipc = mmap(0, PAGE_SIZE, PROT_READ | PROT_WRITE, MAP_SHARED, fd, 0);
  close(fd);
  if(ipc == MAP_FAILED)
    return 0;
  memset(ipc, 0, PAGE_SIZE);
  ipc->magic = IPC_MAGIC;
  ipc->version = DB_VERSION;
  ipc->generation = (uint32)clock_us();
  ipc->postmaster_pid = getpid();
  ipc->nworkers = workers;
  for(uint i = 0; i < workers; i++){
    ipc->slots[i].request_sem = sync_create(SYNC_SEM, 0);
    ipc->slots[i].response_sem = sync_create(SYNC_SEM, 0);
    if(ipc->slots[i].request_sem < 0 || ipc->slots[i].response_sem < 0){
      for(uint j = 0; j <= i; j++){
        if(ipc->slots[j].request_sem >= 0)
          sync_destroy(ipc->slots[j].request_sem);
        if(ipc->slots[j].response_sem >= 0)
          sync_destroy(ipc->slots[j].response_sem);
      }
      munmap(ipc, PAGE_SIZE);
      unlink(IPC_PATH);
      return 0;
    }
  }
  return ipc;
}

// The workers are gone.  Wake their clients and remove the page.
void
ipc_destroy(struct ipc_state *ipc)
{
  for(uint i = 0; i < ipc->nworkers; i++){
    if(ipc->slots[i].state != SLOT_IDLE)
      sync_signal(ipc->slots[i].response_sem, 1);
    destroy_semaphore(ipc->slots[i].request_sem);
    destroy_semaphore(ipc->slots[i].response_sem);
  }
  munmap(ipc, PAGE_SIZE);
  unlink(IPC_PATH);
}

void
ipc_worker_loop(struct database *db, struct ipc_state *ipc, uint worker)
{
  struct ipc_slot *slot = &ipc->slots[worker];
  static struct ipc_request request;
  struct ipc_response response;

  trace_start(db, "worker", worker);
  slot->worker_pid = getpid();
  __sync_synchronize();
  for(;;){
    if(sync_wait(slot->request_sem) < 0)
      break;
    if(slot->state != SLOT_REQUEST)
      continue;
    request = slot->request;
    process_request(db, &request, &response);
    trace_flush();
    slot->response = response;
    atomic_publish(&slot->state, SLOT_RESPONSE);
    if(sync_signal(slot->response_sem, 1) < 0)
      break;
  }
  exit(0);
}

int
ipc_attach(struct ipc_client *client)
{
  int fd;
  memset(client, 0, sizeof(*client));
  client->bytes = PAGE_SIZE;
  fd = open(IPC_PATH, O_RDWR);
  if(fd < 0){
    printf("mygres: server is not running; start /bin/mygresd\n");
    return -1;
  }
  client->state = mmap(0, PAGE_SIZE, PROT_READ | PROT_WRITE,
                       MAP_SHARED, fd, 0);
  close(fd);
  if(client->state == MAP_FAILED){
    client->state = 0;
    return -1;
  }
  if(client->state->magic != IPC_MAGIC ||
     client->state->version != DB_VERSION || !client->state->ready ||
     client->state->nworkers == 0 ||
     client->state->nworkers > MAX_WORKERS){
    munmap(client->state, PAGE_SIZE);
    client->state = 0;
    printf("mygres: stale IPC page; restart /bin/mygresd\n");
    return -1;
  }
  client->next_request = ((uint64)(uint32)getpid()) << 32;
  return 0;
}

void
ipc_detach(struct ipc_client *client)
{
  if(client->state){
    munmap(client->state, client->bytes);
    client->state = 0;
  }
}

int
ipc_submit(struct ipc_client *client, struct ipc_request *request,
           struct ipc_response *response)
{
  struct ipc_slot *slot = 0;

  for(;;){
    if(!client->state->ready)
      return -1;
    for(uint i = 0; i < client->state->nworkers; i++)
      if(atomic_claim(&client->state->slots[i].state,
                      SLOT_IDLE, SLOT_CLAIMED)){
        slot = &client->state->slots[i];
        break;
      }
    if(slot)
      break;
    sched_yield();
  }

  slot->client_pid = getpid();
  slot->request_id = ++client->next_request;
  slot->request = *request;
  memset(&slot->response, 0, sizeof(slot->response));
  atomic_publish(&slot->state, SLOT_REQUEST);
  if(sync_signal(slot->request_sem, 1) < 0 ||
     sync_wait(slot->response_sem) < 0 || slot->state != SLOT_RESPONSE){
    atomic_publish(&slot->state, SLOT_IDLE);
    return -1;
  }
  *response = slot->response;
  atomic_publish(&slot->state, SLOT_IDLE);
  return 0;
}
