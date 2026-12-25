static int
append_wal(uint seg, uint64 off, void *data, uint length)
{
  struct stat st;
  int fd = open(wal_path(seg), O_RDWR);
  if(fd < 0)
    return -1;
  // Appending at a stale offset would leave a hole that ends REDO early.
  if(fstat(fd, &st) < 0 || st.size != off){
    close(fd);
    printf("mygres: WAL changed behind the server\n");
    return -2;
  }
  int ok = pwrite(fd, data, length, off) == (int)length && fsync(fd) == 0;
  close(fd);
  if(ok)
    return 0;
  return truncate_wal(seg, off) < 0 ? -2 : -1;
}
