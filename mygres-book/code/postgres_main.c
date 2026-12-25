void
postgres_main(struct database *db, int fd)
{
  uchar *body;
  uint length;
  char type;
  pq_init(fd);
  session.db = db;
  if(start_session(db) < 0)
    return;
  while(pq_message(&type, &body, &length) == 0 && type != 'X'){
    if(type == 'S')
      sync_message();
    if(type == 'Q'){
      session.skip = 0;
      simple_query((char *)body);
    }
    if(type == 'S' || type == 'Q'){
      if(send_ready() < 0)
        break;
    } else if(type == 'H'){
      if(pq_flush() < 0)
        break;
    } else if(!session.skip && handle_message(type, body, body + length) < 0){
      report_error();
      session.skip = 1;
    }
  }
  tx_end(db, &session.tx);        // a lost connection rolls back
}
