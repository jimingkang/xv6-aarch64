// 建计划树（make_plan），和执行它（next_row）。
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "lexer.h"
#include "tree.h"
#include "catalog.h"
#include "analyze.h"
#include "value.h"
#include "code.h"
#include "plan.h"

static struct plan *
new_plan(int kind, struct plan *child)
{
  struct plan *p = calloc(1, sizeof(*p));
  p->kind = kind;
  p->child = child;
  return p;
}

static int
count_items(struct item *it)
{
  int n = 0;
  for(; it; it = it->next)
    n++;
  return n;
}

static int
contains_aggregate(struct expr *e)
{
  if(e == 0)
    return 0;
  if(is_aggregate(e))
    return 1;
  if(e->kind == E_CALL)
    return contains_aggregate(e->left);
  return contains_aggregate(e->left) || contains_aggregate(e->right);
}

// 从下往上搭：每加一个节点，原来的那棵树成了它的 child。节点的顺序就是
// 各个子句执行的先后，和第 11 步里分析它们的顺序相同。
//
//   Limit           LIMIT 3
//    └ Sort         ORDER BY count(*) DESC
//       └ Aggregate GROUP BY age，count(*)
//          └ Scan   FROM users WHERE age IS NOT NULL
//
// WHERE 没有自己的节点，它是扫描节点的过滤条件：不要的行在最下面就丢掉，
// 不往上传。SELECT 的各项也没有节点，最上面交出来的每一行算一遍就是结果。
int
make_plan(struct statement *st, struct query *q)
{
  struct plan *p;
  struct item *it;
  int i, is_grouped = st->group != 0;
  for(it = st->items; it; it = it->next)
    is_grouped |= contains_aggregate(it->expr);
  for(it = st->order; it; it = it->next)
    is_grouped |= contains_aggregate(it->expr);
  naggregates = 0;

  // 最下面：行从哪里来。
  p = new_plan(st->def ? P_SCAN : P_RESULT, 0);
  p->table = st->def;
  if(st->where){
    p->filter = calloc(1, sizeof(struct code));
    if(gen_code(p->filter, st->where) < 0)
      return -1;
  }
  struct plan *aggregate = 0;
  if(is_grouped){
    p = aggregate = new_plan(P_AGGREGATE, p);
    p->nkeys = count_items(st->group);
    p->keys = calloc(p->nkeys + 1, sizeof(struct code));
    // 分组项是对分组之前的行算的，用普通的办法生成。
    for(it = st->group, i = 0; it; it = it->next, i++)
      if(gen_code(&p->keys[i], it->expr) < 0)
        return -1;
  }
  // SELECT 的各项和排序的键在分组之后算。生成它们的时候会碰到聚合函数，
  // 碰到一个记一个，所以要先生成它们，才知道分组节点要算哪些聚合函数。
  q->nitems = count_items(st->items);
  q->items = calloc(q->nitems + 1, sizeof(struct code));
  for(it = st->items, i = 0; it; it = it->next, i++)
    if(gen_grouped_code(&q->items[i], it->expr, is_grouped ? st : 0) < 0)
      return -1;
  if(st->order){
    p = new_plan(P_SORT, p);
    p->nkeys = count_items(st->order);
    p->keys = calloc(p->nkeys, sizeof(struct code));
    p->desc = calloc(p->nkeys, sizeof(int));
    for(it = st->order, i = 0; it; it = it->next, i++){
      p->desc[i] = it->desc;
      if(gen_grouped_code(&p->keys[i], it->expr, is_grouped ? st : 0) < 0)
        return -1;
    }
  }
  if(aggregate){
    aggregate->naggregates = naggregates;
    aggregate->aggregates = calloc(naggregates + 1, sizeof(struct expr *));
    aggregate->arguments = calloc(naggregates + 1, sizeof(struct code));
    for(i = 0; i < naggregates; i++){
      aggregate->aggregates[i] = aggregates[i];
      // 聚合函数的参数是对每一行算的：sum(age + 1) 里的 age + 1。
      if(aggregates[i]->left->kind != E_STAR &&
         gen_code(&aggregate->arguments[i], aggregates[i]->left) < 0)
        return -1;
    }
  }
  if(st->limit){
    // LIMIT 后面是一个和行无关的数，现在就能算出来。
    struct code code;
    struct context none = { 0, 0, 0 };
    struct value v;
    if(gen_code(&code, st->limit) < 0 || run(&code, &none, &v) < 0)
      return -1;
    if(!v.null){                  // LIMIT NULL 就是不限
      if(v.number < 0){
        printf("执行错误：LIMIT 不能是负数\n");
        return -1;
      }
      p = new_plan(P_LIMIT, p);
      p->limit = v.number;
    }
  }
  q->plan = p;
  return 0;
}

// 像 EXPLAIN 那样把树打印出来，上面的节点在上面。
void
print_plan(struct plan *p, int depth)
{
  printf("%*s%s", depth * 5 + 2, "", depth ? "-> " : "");
  switch(p->kind){
  case P_RESULT:
    printf("Result");
    break;
  case P_SCAN:
    printf("Scan %s", p->table->name);
    break;
  case P_AGGREGATE:
    printf("Aggregate（%d 个分组项，%d 个聚合函数）", p->nkeys, p->naggregates);
    break;
  case P_SORT:
    printf("Sort（%d 个键）", p->nkeys);
    break;
  case P_LIMIT:
    printf("Limit %ld", p->limit);
    break;
  }
  printf("%s\n", p->filter ? "（有过滤条件）" : "");
  if(p->child)
    print_plan(p->child, depth + 1);
}

static void
print_part(const char *what, int i, struct expr *e, struct code *code,
           struct table_def *t)
{
  if(i >= 0)
    printf("%s %d：", what, i);
  else
    printf("%s：", what);
  print_expr(e);
  printf("\n");
  print_code(code, t);
}

// 每个节点用到的指令，从最下面的节点开始，也就是执行的先后。
static void
print_node_code(struct statement *st, struct plan *p)
{
  struct item *it;
  int i;
  if(p->child)
    print_node_code(st, p->child);
  if(p->filter)
    print_part("过滤条件", -1, st->where, p->filter, st->def);
  if(p->kind == P_AGGREGATE){
    for(it = st->group, i = 0; it; it = it->next, i++)
      print_part("分组项", i, it->expr, &p->keys[i], st->def);
    for(i = 0; i < p->naggregates; i++)
      if(p->aggregates[i]->left->kind != E_STAR)
        print_part("聚合函数的参数", i, p->aggregates[i]->left,
                   &p->arguments[i], st->def);
  }
  if(p->kind == P_SORT)
    for(it = st->order, i = 0; it; it = it->next, i++)
      print_part("排序的键", i, it->expr, &p->keys[i], st->def);
}

void
print_query_code(struct statement *st, struct query *q)
{
  struct item *it;
  int i;
  print_node_code(st, q->plan);
  for(it = st->items, i = 0; it; it = it->next, i++)
    print_part("结果项", i, it->expr, &q->items[i], st->def);
}

// ---- 执行 ----
//
// 每个节点只会一件事：交出下一行。上面的节点要一行，它就向下面的节点要
// 若干行，处理以后交出一行。整棵树由最上面的人一行一行地拉着走，所以
// LIMIT 3 拿到三行就不再要了，下面的节点也就停了。
//
// 对应 user/mygres/executor/executor.c 的 next_row()，PostgreSQL 里叫
// ExecProcNode()。

// 分组节点为每一组记着的东西。
struct group {
  struct value *keys;             // 这一组的各个分组项的值
  struct value *results;          // 各个聚合函数到现在为止的结果
  struct group *next;
};

// 排序节点记着的一行：它的上下文，和算好的键。
struct sorted {
  struct context context;
  struct value *keys;
  int index;                      // 进来的先后；键相同的按它排
};

static int
scan_next(struct plan *p, struct context *c)
{
  if(!p->started){
    p->started = 1;
    if(p->kind == P_SCAN)
      p->rows = table_rows(p->table, &p->nrows);
    else
      p->nrows = 1;               // Result：一行，没有列
  }
  while(p->next < p->nrows){
    struct value v;
    c->columns = p->rows ? p->rows + p->next * p->table->ncolumns : 0;
    c->group = c->aggregates = 0;
    p->next++;
    if(p->filter == 0)
      return 1;
    if(run(p->filter, c, &v) < 0)
      return -1;
    // 是 true 才留下；false 和“不知道”都不要。
    if(!v.null && v.number)
      return 1;
  }
  return 0;
}

// 两个值是不是同一组：NULL 和 NULL 算同一组，虽然 NULL = NULL 不是 true。
static int
same_value(const struct value *a, const struct value *b)
{
  if(a->null || b->null)
    return a->null && b->null;
  return compare_values(a, b) == 0;
}

// 把一行算进一组里：每个聚合函数更新自己的结果。
static int
accumulate(struct plan *p, struct group *g, struct context *c)
{
  for(int i = 0; i < p->naggregates; i++){
    struct expr *call = p->aggregates[i];
    struct value *r = &g->results[i], v;
    if(call->left->kind == E_STAR){
      r->number++;                // count(*)：数行
      continue;
    }
    if(run(&p->arguments[i], c, &v) < 0)
      return -1;
    if(v.null)                    // 聚合函数都不看 NULL
      continue;
    if(strcmp(call->text, "count") == 0)
      r->number++;
    else if(r->null)              // 这一组的第一个值
      *r = v;
    else if(strcmp(call->text, "sum") == 0)
      r->number += v.number;
    else if((strcmp(call->text, "min") == 0) == (compare_values(&v, r) < 0) &&
            compare_values(&v, r) != 0)
      *r = v;
  }
  return 0;
}

static struct group *
new_group(struct plan *p, struct value *keys)
{
  struct group *g = calloc(1, sizeof(*g));
  g->keys = calloc(p->nkeys + 1, sizeof(struct value));
  memcpy(g->keys, keys, p->nkeys * sizeof(struct value));
  g->results = calloc(p->naggregates + 1, sizeof(struct value));
  for(int i = 0; i < p->naggregates; i++){
    // count 从 0 数起；其余的在见到第一个值之前是 NULL。
    g->results[i].type = p->aggregates[i]->type;
    g->results[i].null = strcmp(p->aggregates[i]->text, "count") != 0;
  }
  return g;
}

// 分组节点要把下面的行全部读完才能交出第一行：最后一行也可能属于第一组。
static int
aggregate_next(struct plan *p, struct context *c)
{
  if(!p->started){
    struct group **tail = &p->groups;
    struct value keys[p->nkeys + 1];
    int r;
    p->started = 1;
    while((r = next_row(p->child, c)) > 0){
      struct group *g;
      for(int i = 0; i < p->nkeys; i++)
        if(run(&p->keys[i], c, &keys[i]) < 0)
          return -1;
      // 找这一行所在的组。这里一个一个地找；mygres 用哈希表。
      for(g = p->groups; g; g = g->next){
        int i = 0;
        while(i < p->nkeys && same_value(&g->keys[i], &keys[i]))
          i++;
        if(i == p->nkeys)
          break;
      }
      if(g == 0){
        g = *tail = new_group(p, keys);
        tail = &g->next;
      }
      if(accumulate(p, g, c) < 0)
        return -1;
    }
    if(r < 0)
      return -1;
    // 没有 GROUP BY 时整张表是一组，一行也没有，这一组也在：count(*) 是 0。
    if(p->nkeys == 0 && p->groups == 0)
      p->groups = new_group(p, keys);
  }
  if(p->groups == 0)
    return 0;
  // 交出去的不再是表的一行，而是一组。
  c->columns = 0;
  c->group = p->groups->keys;
  c->aggregates = p->groups->results;
  p->groups = p->groups->next;
  return 1;
}

static struct plan *sorting;      // qsort 的比较函数要看键的方向

static int
compare_sorted(const void *x, const void *y)
{
  const struct sorted *a = x, *b = y;
  for(int i = 0; i < sorting->nkeys; i++){
    const struct value *u = &a->keys[i], *v = &b->keys[i];
    int order;
    // NULL 当作比什么都大，和 PostgreSQL 一样：升序时排在最后。
    if(u->null || v->null)
      order = u->null - v->null;
    else
      order = compare_values(u, v);
    if(order)
      return sorting->desc[i] ? -order : order;
  }
  return a->index - b->index;
}

// 排序节点也要先把下面的行全部读完。
static int
sort_next(struct plan *p, struct context *c)
{
  if(!p->started){
    int r, room = 0;
    p->started = 1;
    while((r = next_row(p->child, c)) > 0){
      if(p->nrows == room)
        p->sorted = realloc(p->sorted, (room = room * 2 + 16) * sizeof(*p->sorted));
      struct sorted *s = &p->sorted[p->nrows];
      s->context = *c;
      s->index = p->nrows++;
      s->keys = calloc(p->nkeys, sizeof(struct value));
      for(int i = 0; i < p->nkeys; i++)
        if(run(&p->keys[i], c, &s->keys[i]) < 0)
          return -1;
    }
    if(r < 0)
      return -1;
    sorting = p;
    if(p->nrows)
      qsort(p->sorted, p->nrows, sizeof(*p->sorted), compare_sorted);
  }
  if(p->next == p->nrows)
    return 0;
  *c = p->sorted[p->next++].context;
  return 1;
}

int
next_row(struct plan *p, struct context *c)
{
  switch(p->kind){
  case P_AGGREGATE:
    return aggregate_next(p, c);
  case P_SORT:
    return sort_next(p, c);
  case P_LIMIT:
    // 够数了就说“没有了”，不再向下面要。
    if(p->returned == p->limit)
      return 0;
    p->returned++;
    return next_row(p->child, c);
  default:
    return scan_next(p, c);
  }
}
