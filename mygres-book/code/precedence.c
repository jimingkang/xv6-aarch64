static uint
operator_level(struct scanner *sc, int *op)
{
  if(is_word(sc, "or")){
    *op = OPERATOR_OR;
    return P_OR;
  }
  if(is_word(sc, "and")){
    *op = OPERATOR_AND;
    return P_AND;
  }
  if(is_word(sc, "like")){
    *op = OPERATOR_LIKE;
    return P_LIKE;
  }
  if(sc->token.kind != T_SYMBOL)
    return 0;
  *op = sc->token.symbol;
  switch(sc->token.symbol){
  case '=': case '<': case '>': case T_NE: case T_LE: case T_GE:
    return P_COMPARE;
  case T_CONCAT:
    return P_CONCAT;
  case '+': case '-':
    return P_ADD;
  case '*': case '/': case '%':
    return P_MULTIPLY;
  }
  return 0;
}
