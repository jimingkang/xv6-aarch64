uint32
hash_bytes(void *data, uint n)
{
  uchar *p = data;
  uint32 h = 2166136261U;
  for(uint i = 0; i < n; i++){
    h ^= p[i];
    h *= 16777619U;
  }
  return h;
}
