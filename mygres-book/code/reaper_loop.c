static void
reaper_loop(struct database *db, struct ipc_state *ipc, int death_fd)
{
  char byte;
  while(read(death_fd, &byte, 1) > 0)
    ;
  printf("mygres: postmaster died; stopping server processes\n");
  stop_server(db, ipc);
  exit(0);
}
