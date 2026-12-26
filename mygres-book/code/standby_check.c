static int
standby_check(struct database *db)
{
  struct shm_state *s = db->shm;
  struct staged_tx *mine = &s->staged[db->self];
  int changes = 0;
  for(uint i = 0; i < mine->nops; i++)
    changes |= mine->ops[i].type != OP_LOCK;
  if(!changes || !s->cluster.enabled || s->cluster.writable)
    return 0;
  int leader = s->cluster.raft.leader;
  if(leader < 0 || leader == (int)s->cluster.file.self)
    return fail("25006", "this node is a standby, and the cluster has no primary "
                         "at the moment");
  return fail("25006", "this node is a standby; the primary is node %d", leader);
}
