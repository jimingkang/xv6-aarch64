static int
read_all(void *buffer, uint n)
{
  uint done = 0;
  while(done < n){
    while(watch && socket_wait(connection, 500) == 0)
      if(!watch())
        return -1;
    int r = read(connection, (char *)buffer + done, n - done);
    if(r <= 0)
      return -1;
    done += r;
  }
  return 0;
}
