void
shared_lock(volatile uint32 *lock)
{
  while(!atomic_claim(lock, 0, 1))
    sched_yield();
}
