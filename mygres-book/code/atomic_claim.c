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
