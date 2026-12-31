void
btree_seek(struct shm_state *s, struct bt_key *key, struct bt_cursor *c)
{
  struct bt_path path;
  bt_descend(s, key, &path);
  c->page = path.page[path.depth - 1];
  c->pos = path.pos[path.depth - 1];
}
