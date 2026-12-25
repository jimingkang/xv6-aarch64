int
create_shared_memory(struct database *db)
{
  memset(db, 0, sizeof(*db));
  db->shm_bytes = roundup_page(sizeof(struct shm_state));
  db->shm = mmap(0, db->shm_bytes, PROT_READ | PROT_WRITE,
                 MAP_SHARED | MAP_ANONYMOUS, -1, 0);     // zero-filled
  if(db->shm == MAP_FAILED){
    db->shm = 0;
    return -1;
  }
  db->shm->magic = SHM_MAGIC;
  db->shm->version = DB_VERSION;
  return 0;
}
