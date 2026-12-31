// The reference: mjavac's own recursive-descent parser.
//
// This file includes javac/mjavac.c unchanged, calls its lex() and
// parse_stmt(), and prints each tree in the format grammar.py describes.
// The other parsers in this directory are right when they print the same.

#define main mjavac_main
#include "../javac/mjavac.c"
#undef main

static void
dump_ty(Ty *t)
{
  switch(t->k){
  case TY_INT: printf("int"); break;
  case TY_BOOL: printf("boolean"); break;
  case TY_VOID: printf("void"); break;
  case TY_LONG: printf("long"); break;
  case TY_ARRAY: dump_ty(t->elem); printf("[]"); break;
  default: printf("%s", t->cname); break;
  }
}

static void dump(Node *n);

static void
dump_opt(Node *n)
{
  if(n) dump(n); else printf("-");
}

static void
dump_list(Vec *v)
{
  for(int i = 0; i < v->n; i++){ printf(" "); dump(v->v[i]); }
}

static void
dump(Node *n)
{
  switch(n->kind){
  case E_NUM: printf("(num %ld)", n->num); break;
  case E_BOOL: printf("(bool %ld)", n->num); break;
  case E_NULL: printf("null"); break;
  case E_THIS: printf("this"); break;
  case E_NAME: printf("(name %s)", n->name); break;
  case E_FIELD: printf("(field "); dump(n->a); printf(" %s)", n->name); break;
  case E_INDEX: printf("(index "); dump(n->a); printf(" "); dump(n->b); printf(")"); break;
  case E_CALL: printf("(call %s ", n->name); dump_opt(n->a); dump_list(&n->list); printf(")"); break;
  case E_NEW: printf("(new %s", n->name); dump_list(&n->list); printf(")"); break;
  case E_NEWARR: printf("(newarr "); dump_ty(&n->ty); printf(" "); dump(n->a); printf(")"); break;
  case E_BIN: printf("(bin %s ", n->name); dump(n->a); printf(" "); dump(n->b); printf(")"); break;
  case E_NOT: printf("(not "); dump(n->a); printf(")"); break;
  case E_NEG: printf("(neg "); dump(n->a); printf(")"); break;
  case E_COND:
    printf("(cond "); dump(n->a); printf(" "); dump(n->b); printf(" "); dump(n->c); printf(")");
    break;
  case S_BLOCK: printf("(block"); dump_list(&n->list); printf(")"); break;
  case S_VAR: printf("(var "); dump_ty(&n->ty); printf(" %s ", n->name); dump_opt(n->a); printf(")"); break;
  case S_ASSIGN:
    printf(n->num ? "(assign1 " : "(assign "); dump(n->a); printf(" "); dump(n->b); printf(")");
    break;
  case S_EXPR: printf("(expr "); dump(n->a); printf(")"); break;
  case S_IF:
    printf("(if "); dump(n->a); printf(" "); dump(n->b); printf(" "); dump_opt(n->c); printf(")");
    break;
  case S_WHILE: printf("(while "); dump(n->a); printf(" "); dump(n->b); printf(")"); break;
  case S_RETURN: printf("(return "); dump_opt(n->a); printf(")"); break;
  default:
    fprintf(stderr, "rd_dump: statement kind %d is outside the subset\n", n->kind);
    exit(1);
  }
}

int
main(int argc, char **argv)
{
  if(argc != 2){
    fprintf(stderr, "usage: rd FILE\n");
    return 2;
  }
  srcname = argv[1];
  lex(readfile(argv[1]));
  while(peek()->kind != T_EOF){
    dump(parse_stmt());
    printf("\n");
  }
  return 0;
}
