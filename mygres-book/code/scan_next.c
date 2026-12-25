int
scan_next(struct scanner *sc)
{
  static struct { char *text; int symbol; } pairs[] = {
    { "<>", T_NE }, { "!=", T_NE }, { "<=", T_LE }, { ">=", T_GE },
    { "||", T_CONCAT }, { "::", T_CAST },
  };
  struct token *t = &sc->token;
  if(sc->failed)
    return -1;
  memset(t, 0, sizeof(*t));
  if(skip_space(sc) < 0)
    return scan_error(sc, "42601", "unterminated comment");
  uchar *p = (uchar *)sc->next;
  t->position = sc->next - sc->start + 1;
  t->text = sc->next;
  if(*p == 0)
    return 0;                     // T_END
  if(*p == '\'' || *p == '"')
    return scan_quoted(sc, p);
  if(is_name_start(*p)){
    while(is_name_start(*p) || is_digit(*p) || *p == '$')
      p++;
    t->kind = T_NAME;
    t->length = (char *)p - sc->next;
    t->text = palloc(t->length + 1);
    if(t->text == 0){
      sc->failed = 1;
      return -1;
    }
    for(uint i = 0; i < t->length; i++){
      char c = sc->next[i];
      t->text[i] = c >= 'A' && c <= 'Z' ? c + 32 : c;
    }
  } else if(is_digit(*p) || (*p == '$' && is_digit(p[1])) ||
            (*p == '.' && is_digit(p[1]))){
    t->kind = *p == '$' ? T_PARAM : T_NUMBER;
    if(*p == '$')
      p++;
    while(is_digit(*p))
      p++;
    if(t->kind == T_NUMBER && *p == '.'){
      t->kind = T_DECIMAL;
      for(p++; is_digit(*p); p++)
        ;
    }
    if(t->kind != T_PARAM && (*p == 'e' || *p == 'E')){
      uchar *q = p + 1;
      q += *q == '+' || *q == '-';
      if(is_digit(*q)){
        t->kind = T_DECIMAL;
        for(p = q; is_digit(*p); p++)
          ;
      }
    }
    t->length = (char *)p - sc->next;
    if(is_name_start(*p))
      return scan_error(sc, "42601", "trailing junk after a number");
  } else {
    t->kind = T_SYMBOL;
    t->symbol = *p;
    t->length = 1;
    for(uint i = 0; i < sizeof(pairs) / sizeof(pairs[0]); i++)
      if(p[0] == pairs[i].text[0] && p[1] == pairs[i].text[1]){
        t->symbol = pairs[i].symbol;
        t->length = 2;
      }
    p += t->length;
  }
  sc->next = (char *)p;
  return 0;
}
