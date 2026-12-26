static int
link_io(struct cluster_proc *me, int fd, void *data, uint n, int out)
{
  for(uint done = 0; done < n; ){
    atomic_publish(&me->blocked, IO_BLOCKED);
    int r = out ? write(fd, (uchar *)data + done, n - done) :
                  read(fd, (uchar *)data + done, n - done);
    if(!atomic_claim(&me->blocked, IO_BLOCKED, IO_BUSY))
      exit(0);                    // the ticker is about to kill us
    if(r <= 0)
      return -1;
    done += r;
  }
  return 0;
}
