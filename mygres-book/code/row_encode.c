int
row_encode(struct table_def *t, struct value *values, struct db_row *row)
{
  uint pos = 2, nulls = 0;
  for(uint i = 0; i < t->ncolumns; i++){
    struct value *v = &values[i];
    uint32 type = t->columns[i].type;
    if(v->null){
      if(t->columns[i].not_null)
        return fail("23502", "null value in column \"%s\" of relation \"%s\" "
                    "violates not-null constraint", t->columns[i].name, t->name);
      nulls |= 1U << i;
      continue;
    }
    int width = type_width(type);
    uint n = width < 0 ? v->length : (uint)width;
    uint head = width >= 0 ? 0 : n < 128 ? 1 : 2;
    if(n > ROW_DATA || pos + head + n > ROW_DATA)
      return fail("54000", "row is too big: the columns of a row must fit "
                           "into %d bytes", (int)ROW_DATA);
    if(head == 2)
      row->data[pos++] = 0x80 | n >> 8;
    if(head)
      row->data[pos++] = n;
    if(in_text(type))
      memmove(row->data + pos, v->text, n);
    else if(type == TYPE_FLOAT4){
      float f = v->real;
      memmove(row->data + pos, &f, n);
    } else
      memmove(row->data + pos, &v->number, n);
    pos += n;
  }
  row->data[0] = nulls;
  row->data[1] = nulls >> 8;
  row->length = pos;
  return 0;
}
