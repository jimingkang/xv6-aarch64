uint older = 0;
if(r.first[1] && (!r.first[0] || r.first_lsn[1] < r.first_lsn[0]))
  older = 1;
uint newer = !older;
// A finished checkpoint that did not get to empty the older segment.
int skip = r.first[newer] && r.first_lsn[newer] <= s->checkpoint_lsn;
if(!skip && redo_segment(s, &r, older, r.size[newer] == 0, verbose) < 0)
  goto out;
