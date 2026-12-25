void
pq_end(void)
{
  if(broken)
    return;
  uint length = output_used - message_start;
  for(uint i = 0; i < 4; i++)
    output[message_start + i] = length >> (24 - 8 * i);
  if(output_used >= FLUSH_AT)
    pq_flush();
}
