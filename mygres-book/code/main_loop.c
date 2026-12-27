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
