int
authenticate(struct database *db, char *user)
{
  int n = load_file();
  if(n < 0 || (n > 0 && exchange(db, user) < 0)){
    // The same answer whatever went wrong.
    fail("28P01", "password authentication failed for user \"%s\"", user);
    pq_error("FATAL", &last_error);
    pq_flush();
    return -1;
  }
  send_authentication(0, 0, 0);
  return 0;
}
