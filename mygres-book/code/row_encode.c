int
row_encode(struct table_def *t, struct value *values, struct db_row *row)
{
  uint pos = 2, nulls = 0;
  for(uint i = 0; i < t->ncolumns; i++){
    struct value *v = &values[i];
    if(v->null){
      if(t->columns[i].not_null)
        return fail("23502", "null value in column \"%s\" of relation \"%s\" "
                    "violates not-null constraint", t->columns[i].name, t->name);
      nulls |= 1U << i;
      continue;
    }
    int text = t->columns[i].type == TYPE_TEXT;
    uint n = text ? v->length + 1 : type_width(t->columns[i].type);
    if(pos + n > ROW_DATA)
      return fail("54000", "row is too big: the columns of a row must fit "
                           "into %d bytes", ROW_DATA);
    if(text){
      row->data[pos] = v->length;
      memmove(row->data + pos + 1, v->text, v->length);
    } else
      memmove(row->data + pos, &v->number, n);  // little endian
    pos += n;
  }
  row->data[0] = nulls;
  row->data[1] = nulls >> 8;
  row->length = pos;
  return 0;
}
