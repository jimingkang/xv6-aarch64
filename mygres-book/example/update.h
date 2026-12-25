struct node {
  char *text;
  struct node *left, *right;
};

struct update {
  char *table, *column;
  struct node *value, *where;
};
