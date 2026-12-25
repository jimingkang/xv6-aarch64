uint64
order_key(int64 n)
{
  return (uint64)n ^ (1UL << 63);
}
