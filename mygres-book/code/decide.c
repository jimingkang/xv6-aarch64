static int
decide(struct scope *sc, struct expr *e, uint32 type)
{
  if(e->type != TYPE_UNKNOWN)
    return 0;
  if(e->kind == E_PARAM && sc->params->types[e->index] == 0)
    sc->params->types[e->index] = type;
  else if(e->kind == E_CONST && value_cast(&e->value, type, &e->value) < 0)
    return -1;
  e->type = type;
  return 0;
}
