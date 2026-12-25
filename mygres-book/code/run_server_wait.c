if(ok){
  ipc->checkpointer_pid = s->checkpointer_pid;
  atomic_publish(&ipc->ready, 1);
  printf("mygres: postmaster pid=%d anonymous-shared=%l bytes workers=%d\n",
         getpid(), db.shm_bytes, workers);
  printf("mygres: local clients use %s, SQL clients TCP port 5432\n", IPC_PATH);
  int pid = wait(0);
  printf("mygres: server process %d died; restarting\n", pid);
} else
  printf("mygres: cannot start server processes\n");
stop_server(&db, ipc);
close(death[0]);
close(death[1]);
destroy_shared_memory(&db);
return ok ? 0 : -1;
