int
gw_open(struct database *db)
{
  struct shm_state *s = db->shm;
  uint64 start = clock_us();
  struct error e;
  remote.db = db;
  for(;;){
    int primary = cluster_primary(s);
    if(primary == (int)s->cluster.file.self){
      gw_close();
      return 1;
    }
    // Nothing is due from the primary, so something to read is its goodbye.
    if(remote.fd >= 0 && (int)remote.peer == primary &&
       socket_wait(remote.fd, 0) == 0)
      return 0;
    gw_close();
    if(primary >= 0 && cluster_link_ok(s, primary) &&
       (remote.fd = cluster_sql_dial(db, primary)) >= 0){
      char type = 0;
      uchar *body;
      uint n;
      remote.peer = primary;
      remote.count++;
      while(gw_get(&type, &body, &n) == 0 && type == 'l')
        ;                         // see send_ready()
      if(remote.fd >= 0 && type == 'Z')
        return 0;
      if(remote.fd >= 0 && type == 'E'){      // it has no room
        gw_error(body, n, &e);
        gw_close();
        return fail(e.code, "%s", e.message);
      }
      gw_close();
    }
    if(clock_us() - start >= GW_WAIT_US)
      break;
    usleep(RAFT_ELECTION_US / 20);
  }
  return fail("25006", "the cluster has no primary at the moment");
}
