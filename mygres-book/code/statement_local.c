static int
statement_local(struct statement *st)
{
  switch(st->kind){
  case S_EMPTY: case S_SHOW: case S_SET: case S_SET_TRANSACTION:
  case S_COMMIT: case S_ROLLBACK:
  case S_SAVEPOINT: case S_ROLLBACK_TO: case S_RELEASE:
    return 1;
  case S_SELECT:
    return !st->for_update;
  case S_BEGIN:
    return st->read_only > 0 || (st->read_only < 0 && session.read_only);
  default:
    return st->explain != 0;
  }
}
