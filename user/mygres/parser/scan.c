#include "user/mygres/mygres.h"
#include "user/mygres/nodes.h"

// Lexical analysis: SQL text to tokens.

static int
is_digit(int c)
{
  return c >= '0' && c <= '9';
}

static int
is_name_start(int c)
{
  // Bytes above 127 belong to UTF-8 letters.
  return (c >= 'a' && c <= 'z') || (c >= 'A' && c <= 'Z') || c == '_' || c >= 128;
}

static int
scan_error(struct scanner *sc, char *code, char *message)
{
  sc->failed = 1;
  sc->token.kind = T_END;
  return fail(code, "%s", message);
}

// Skip blanks and comments.  -1: a comment does not end.
static int
skip_space(struct scanner *sc)
{
  uchar *p = (uchar *)sc->next;
  for(;;){
    if(*p == ' ' || (*p >= '\t' && *p <= '\r'))
      p++;
    else if(p[0] == '-' && p[1] == '-')
      while(*p && *p != '\n')
        p++;
    else if(p[0] == '/' && p[1] == '*'){
      int level = 0;              // comments nest in SQL
      do {
        if(*p == 0)
          return -1;
        if(p[0] == '/' && p[1] == '*'){
          level++;
          p += 2;
        } else if(p[0] == '*' && p[1] == '/'){
          level--;
          p += 2;
        } else
          p++;
      } while(level);
    } else
      break;
  }
  sc->next = (char *)p;
  return 0;
}

// 'text' or "name", with the quote doubled to stand for itself.
static int
scan_quoted(struct scanner *sc, uchar *p)
{
  struct token *t = &sc->token;
  int quote = *p++;
  uint n = 0;
  for(uchar *q = p; *q; q++, n++)
    if(*q == quote && *++q != quote)
      break;
  char *out = palloc(n + 1);
  if(out == 0){
    sc->failed = 1;
    return -1;
  }
  t->text = out;
  for(;; p++){
    if(*p == 0)
      return scan_error(sc, "42601", quote == '"' ?
        "unterminated quoted identifier" : "unterminated quoted string");
    if(*p == quote && *++p != quote)
      break;
    *out++ = *p;
  }
  t->length = out - t->text;
  t->kind = quote == '"' ? T_NAME : T_STRING;
  t->quoted = 1;
  sc->next = (char *)p;
  return 0;
}

// Read the next token into sc->token.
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
