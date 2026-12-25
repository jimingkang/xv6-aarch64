void
pq_begin(char type)
{
  uint32 length = 0;
  pq_put_bytes(&type, 1);
  message_start = output_used;
  pq_put_bytes(&length, 4);
}
