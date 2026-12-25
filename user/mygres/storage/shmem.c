#include "user/mygres/mygres.h"

// The shared area, its spin lock and the semaphores.

void
shared_lock(volatile uint32 *lock)
{
  while(!atomic_claim(lock, 0, 1))
    sched_yield();
}

void
shared_unlock(volatile uint32 *lock)
{
  atomic_publish(lock, 0);
}

int
atomic_claim(volatile uint32 *word, uint32 expected, uint32 desired)
{
  uint32 old, failed;
  for(;;){
    asm volatile("ldaxr %w0, [%1]"
                 : "=&r"(old) : "r"(word) : "memory");
    if(old != expected){
      asm volatile("clrex" ::: "memory");
      return 0;
    }
    asm volatile("stxr %w0, %w1, [%2]"
                 : "=&r"(failed) : "r"(desired), "r"(word) : "memory");
    if(failed == 0)
      return 1;
  }
}

void
atomic_publish(volatile uint32 *word, uint32 value)
{
  asm volatile("stlr %w0, [%1]" :: "r"(value), "r"(word) : "memory");
}

int
create_semaphores(struct shm_state *s)
{
  int ok = (s->ckpt_sem = sync_create(SYNC_SEM, 0)) >= 0;
  for(uint i = 0; i < MAX_BACKENDS; i++)
    ok = (s->waiters[i].sem = ok ? sync_create(SYNC_SEM, 0) : -1) >= 0 && ok;
  return ok ? 0 : -1;
}

void
destroy_semaphore(int sem)
{
  // Refused while a dying process is still inside sync_wait().
  for(int i = 0; sem >= 0 && sync_destroy(sem) < 0 && i < 50; i++)
    usleep(2000);
}

// Created by the postmaster before it forks, so every backend inherits the
// mapping.  Programs started on their own cannot attach to it.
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

void
destroy_shared_memory(struct database *db)
{
  if(db->shm)
    munmap(db->shm, db->shm_bytes);
  db->shm = 0;
}
