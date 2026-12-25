static int
read_all(void *buffer, uint n)
{
  uint done = 0;
  while(done < n){
    int r = read(connection, (char *)buffer + done, n - done);
    if(r <= 0)
      return -1;
    done += r;
  }
  return 0;
}
