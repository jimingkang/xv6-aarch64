#include "user/mygres/libpq/libpq.h"
#include "user/mygres/nodes.h"

// The main loop of a SQL backend ("traffic cop"): receive a message, run what it
// asks for through parser and executor, send the result.
//
// A transaction is explicit (tx.block) between BEGIN and COMMIT.  Otherwise it is
// implicit and ends with the query string, or in the extended protocol with Sync.

// A prepared statement, or a portal: a statement with parameter values.  Both
// keep the SQL text, which is parsed again on every use; so a changed table never
// matters.
struct prepared {
  struct prepared *next;
  int portal;
  char *name;
  char *sql;
  struct params params;
  uint nformats;                  // of the result columns
  uchar formats[MAX_TARGETS];     // 1: binary
  int remote;                     // gateway: the primary's session has it too
  int remote_only;                //   and it was never checked here
};

#define MAX_PREPARED 128U

static struct {
  struct database *db;
  struct transaction tx;
  uint32 isolation;               // of transactions that do not name one
  int read_only;
  struct prepared *prepared;
  uint nprepared;
  int skip;                       // after an error, up to Sync
  int gateway;                    // SET gateway: the primary does what cannot be done here
  int forwarded;                  // the client is the backend of another node: this one
  uint peer;
} session;

static int gateway_on(void);
static char gateway_status(void);
static int handle_message(char type, uchar *body, uchar *end);

static struct statement statement;
static struct params no_params;

static char *isolation_names[] = {
  "read committed", "read uncommitted", "repeatable read", "serializable"
};

// ---- results ----

struct output {
  struct prepared *portal;        // for the formats, or 0
};

static int
binary_column(struct prepared *portal, uint i)
{
  if(portal == 0 || portal->nformats == 0)
    return 0;
  return portal->formats[portal->nformats == 1 ? 0 : i];
}

static void
send_row_description(struct statement *st, struct prepared *portal)
{
  pq_begin('T');
  pq_put16(st->ntargets);
  for(uint i = 0; i < st->ntargets; i++){
    uint32 type = st->targets[i].expr->type;
    pq_put_string(st->targets[i].name);
    pq_put32(0);                  // table and column: not told
    pq_put16(0);
    pq_put32(type);
    pq_put16(type_width(type));
    pq_put32(st->targets[i].expr->typmod);
    pq_put16(binary_column(portal, i));
  }
  pq_end();
}

// The binary form of PostgreSQL: numbers in network byte order.
static void
send_binary(struct value *v)
{
  int width = type_width(v->type);
  if(v->type == TYPE_NUMERIC){    // see numeric_send() there
    uchar *p = (uchar *)v->text;
    uint n = v->length / 2 - 1;
    pq_put32(8 + 2 * n);
    pq_put16(n);
    pq_put16(n ? p[1] - 128 : 0);
    pq_put16(p[0] >> 7 ? 0x4000 : 0);
    pq_put16(p[0] & 127);
    for(uint i = 1; i <= n; i++)
      pq_put16(p[2 * i] | p[2 * i + 1] << 8);
    return;
  }
  if(width < 0 || v->type == TYPE_UUID){
    pq_put32(v->length);
    pq_put_bytes(v->text, v->length);
    return;
  }
  union { float real; uint32 bits; } f = { v->real };
  pq_put32(width);
  if(v->type == TYPE_FLOAT4)
    pq_put32(f.bits);
  else if(width == 8)
    pq_put64(v->number);          // also the bits of a double
  else if(width == 4)
    pq_put32(v->number);
  else if(width == 2)
    pq_put16(v->number);
  else {
    char byte = v->number;
    pq_put_bytes(&byte, 1);
  }
}

static int
send_row(void *arg, struct value *values, uint count)
{
  struct output *out = arg;
  pq_begin('D');
  pq_put16(count);
  for(uint i = 0; i < count; i++){
    struct value *v = &values[i];
    char *text;
    if(v->null){
      pq_put32(0xffffffffU);
      continue;
    }
    if(binary_column(out->portal, i)){
      send_binary(v);
      continue;
    }
    int n = value_text(v, &text);
    if(n < 0)
      return -1;
    pq_put32(n);
    pq_put_bytes(text, n);
  }
  pq_end();
  return 0;
}

static void
send_tag(char *tag)
{
  TRACE(0, "answer: %s", tag);
  pq_begin('C');
  pq_put_string(tag);
  pq_end();
}

static void
send_empty(char type)
{
  pq_begin(type);
  pq_end();
}

static int
send_ready(void)
{
  struct transaction *tx = &session.tx;
  char status = !tx->block ? 'I' : tx->failed ? 'E' : 'T';
  if(gateway_status())            // the transaction is the primary's
    status = gateway_status();
  if(session.forwarded){          // see relay()
    pq_begin('l');
    pq_put64(cluster_position(session.db->shm));
    pq_end();
  }
  pq_begin('Z');
  pq_put_bytes(&status, 1);
  pq_end();
  trace_flush();
  return pq_flush();
}

// Report last_error.  Inside BEGIN the transaction fails with it.
static void
report_error(void)
{
  struct error e = last_error;
  struct transaction *tx = &session.tx;
  TRACE(0, "%s: %s", e.code, e.message);
  if(tx->active && !tx->failed){
    // What we complain about must not be undone by a crash.
    tx_statement_end(session.db, tx, 0);
    if(tx->block)
      tx_fail(session.db, tx);
    else
      tx_end(session.db, tx);
  }
  pq_error("ERROR", &e);
}

// ---- transactions and settings ----

static int
commit(void)
{
  int r = tx_commit(session.db, &session.tx, 0);
  tx_end(session.db, &session.tx);  // a failed COMMIT ends it too
  return r;
}

static void
begin(void)
{
  if(session.tx.active)
    return;
  tx_begin(session.db, &session.tx, session.isolation);
  session.tx.read_only = session.read_only;
}

static int
isolation_value(struct value *v)
{
  for(uint i = 0; i < 4; i++)
    if(v->length == strlen(isolation_names[i]) &&
       memcmp(v->text, isolation_names[i], v->length) == 0)
      return i;
  return fail("22023", "invalid value for an isolation level");
}

static int
set_transaction(struct statement *st)
{
  struct transaction *tx = &session.tx;
  if(st->session){
    if(st->isolation >= 0)
      session.isolation = st->isolation;
    if(st->read_only >= 0)
      session.read_only = st->read_only;
    return 0;
  }
  if(!tx->block)
    return fail("25P01", "SET TRANSACTION can only be used in transaction blocks");
  if(tx->queried && st->isolation >= 0)
    return fail("25001", "SET TRANSACTION ISOLATION LEVEL must be called before "
                         "any query");
  if(st->isolation >= 0)
    tx->isolation = st->isolation;
  if(st->read_only >= 0)
    tx->read_only = st->read_only;
  return 0;
}

static int
set_setting(struct statement *st)
{
  int current = strcmp(st->setting, "transaction_isolation") == 0;
  int trace = strcmp(st->setting, "trace") == 0;      // of the whole server
  if(trace || strcmp(st->setting, "gateway") == 0){
    struct value *v = &st->setting_value;
    int on = v->length == 2 && memcmp(v->text, "on", 2) == 0;
    if(!on && (v->length != 3 || memcmp(v->text, "off", 3) != 0))
      return fail("22023", "%s is either on or off", st->setting);
    if(trace)
      session.db->shm->trace = on;
    else
      session.gateway = on;
    return 0;
  }
  if(!current && strcmp(st->setting, "default_transaction_isolation") != 0)
    return 0;                     // clients set many that do not matter here
  st->session = !current;
  st->isolation = isolation_value(&st->setting_value);
  return st->isolation < 0 ? -1 : set_transaction(st);
}

// Make the statement a SELECT of one constant, for SHOW and EXPLAIN.
static int
select_text(struct statement *st, char *name, char *text)
{
  struct expr *e = palloc(sizeof(*e));
  if(e == 0)
    return -1;
  e->kind = E_CONST;
  e->type = e->value.type = TYPE_TEXT;
  e->typmod = -1;
  e->value.text = text;
  e->value.length = strlen(text);
  st->ntargets = 1;
  st->targets[0].name = name;
  st->targets[0].expr = e;
  return 0;
}

// EXPLAIN: plan the statement, and answer with the plan in place of its rows.
#define PLAN_LINES 24
static char *plan_lines[PLAN_LINES];
static uint plan_nlines;

static int
make_explain(struct statement *st, struct params *params)
{
  struct context c = { params, 0, 0, 0, 1 };
  struct plan *plan;
  int n;
  plan_lines[0] = "";
  plan_nlines = 1;
  if(params->count == 0 || params->bound){    // else only described so far
    if(plan_statement(st, &c, &plan) < 0 ||
       (n = explain_plan(st, &c, plan, plan_lines, PLAN_LINES)) < 0)
      return -1;
    plan_nlines = n;
  }
  return select_text(st, "QUERY PLAN", plan_lines[0]);
}

static int
make_show(struct statement *st)
{
  static struct { char *name, *value; } fixed[] = {
    { "server_version", "16.0-mygres" }, { "server_encoding", "UTF8" },
    { "client_encoding", "UTF8" }, { "standard_conforming_strings", "on" },
    { "timezone", "UTC" }, { "search_path", "public" }, { "datestyle", "ISO, MDY" },
  };
  char *value = 0;
  if(strcmp(st->setting, "transaction_isolation") == 0)
    value = isolation_names[session.tx.active ? session.tx.isolation :
                                                session.isolation];
  if(strcmp(st->setting, "default_transaction_isolation") == 0)
    value = isolation_names[session.isolation];
  if(strcmp(st->setting, "gateway") == 0)
    value = session.gateway ? "on" : "off";
  for(uint i = 0; i < sizeof(fixed) / sizeof(fixed[0]); i++)
    if(strcmp(st->setting, fixed[i].name) == 0)
      value = fixed[i].value;
  // How a client finds the primary of a cluster.  A session with a gateway
  // takes changes on every node.
  int cluster = strcmp(st->setting, "cluster") == 0;
  if(cluster || strcmp(st->setting, "transaction_read_only") == 0){
    static char text[160];
    static char *role[] = { "standby", "candidate", "primary" };
    struct shm_state *s = session.db->shm;
    struct cluster_state *c = &s->cluster;
    shared_lock(&s->lock);
    value = c->enabled && !c->writable && !gateway_on() ? "on" : "off";
    if(cluster && c->enabled){
      format_text(text, sizeof(text), "node %d of %d: %s, term %l, primary %d, "
                  "applied %l, committed %l, log end %l", c->file.self,
                  c->file.nnodes, role[c->raft.role], c->raft.term, c->raft.leader,
                  s->next_lsn, c->raft.commit, c->flushed_lsn);
      value = text;
    } else if(cluster)
      value = "not a cluster";
    shared_unlock(&s->lock);
  }
  // How often the B-tree was walked from its root, to see what a scan costs.
  if(strcmp(st->setting, "index_descents") == 0){
    static char text[24];
    format_text(text, sizeof(text), "%l", session.db->shm->index_descents);
    value = text;
  }
  if(value == 0)
    return fail("42704", "unrecognized configuration parameter \"%s\"",
                st->setting);
  return select_text(st, st->setting, value);
}

// ---- running a statement ----

// table_column_suffix, cut off where it must be, for an index without a name.
// Names that are taken get a number.
static int
choose_index_name(struct table_def *t, uint column, char *suffix)
{
  static struct table_def other;
  char *name = t->columns[column].index_name;
  for(int n = 0; ; n++){
    char number[12] = "";
    int taken = 0;
    if(n)
      format_text(number, sizeof(number), "%d", n);
    uint end = strlen(suffix) + strlen(number);
    uint length = format_text(name, NAME_LEN - end, "%s_%s", t->name,
                              t->columns[column].name);
    if(strcmp(suffix, "_pkey") == 0)
      length = format_text(name, NAME_LEN - end, "%s", t->name);
    strcpy(name + length, suffix);
    strcpy(name + length + strlen(suffix), number);
    for(uint i = 0; i < t->ncolumns; i++)
      if(i != column && t->columns[i].index != INDEX_NONE &&
         strcmp(t->columns[i].index_name, name) == 0)
        taken = 1;
    if(!taken && catalog_find_index(session.db, name, &other) < 0)
      return 0;
  }
}

static int
create_index(struct statement *st, struct transaction *tx, struct table_def *t)
{
  int column = -1;
  for(uint i = 0; i < t->ncolumns; i++)
    if(strcmp(t->columns[i].name, st->column_names[0]) == 0)
      column = i;
  if(column < 0)
    return fail("42703", "column \"%s\" does not exist", st->column_names[0]);
  char *name = st->index_name;
  if(name == 0){
    choose_index_name(t, column, "_idx");
    name = t->columns[column].index_name;
  }
  return catalog_create_index(session.db, tx, t, column, name, st->unique, 0);
}

// CREATE and DROP commit on their own.
static int
run_ddl(struct statement *st)
{
  static struct table_def old;
  struct database *db = session.db;
  struct transaction *tx = &session.tx;
  int create = st->kind == S_CREATE_TABLE || st->kind == S_CREATE_INDEX;
  int column = 0, exists, r;
  if(tx->block)
    return fail("25001", "%s cannot run inside a transaction block",
                create ? "CREATE" : "DROP");
  if(tx->active && commit() < 0)
    return -1;
  if(st->index_name)
    exists = (column = catalog_find_index(db, st->index_name, &old)) >= 0;
  else
    exists = st->kind != S_CREATE_INDEX &&
             catalog_get(db, st->table_name, &old) == 0;
  if(st->if_exists && exists == create)
    return 0;
  if(!exists && !create)
    return -1;
  if(st->kind == S_CREATE_INDEX && catalog_get(db, st->table_name, &old) < 0)
    return -1;
  tx_begin(db, tx, ISO_READ_COMMITTED);
  tx->read_only = session.read_only;
  switch(st->kind){
  case S_CREATE_TABLE:
    for(uint i = 0; i < st->table.ncolumns; i++)
      if(st->table.columns[i].index != INDEX_NONE)
        choose_index_name(&st->table, i,
                          st->table.pkey == (int)i ? "_pkey" : "_key");
    r = catalog_create(db, tx, &st->table);
    break;
  case S_CREATE_INDEX:
    r = create_index(st, tx, &old);
    break;
  case S_DROP_INDEX:
    r = catalog_drop_index(db, tx, &old, column);
    break;
  default:
    r = catalog_drop(db, tx, &old);
  }
  return r < 0 ? -1 : commit();
}

static int
run_query(struct statement *st, struct params *params, struct prepared *portal,
          int describe, int last, char *tag, uint tag_size)
{
  static char *names[] = { [S_SELECT] = "SELECT", [S_INSERT] = "INSERT 0",
                           [S_UPDATE] = "UPDATE", [S_DELETE] = "DELETE" };
  struct output out = { portal };
  struct transaction *tx = &session.tx;
  begin();
  if(analyze(session.db, st, params) < 0)
    return -1;
  if(st->explain){
    if(make_explain(st, params) < 0)
      return -1;
    if(describe)
      send_row_description(st, 0);
    for(uint i = 0; i < plan_nlines; i++){
      struct value *line = &st->targets[0].expr->value;
      line->text = plan_lines[i];
      line->length = strlen(plan_lines[i]);
      if(send_row(&out, line, 1) < 0)
        return -1;
    }
    strcpy(tag, "EXPLAIN");
    return tx->block || !last ? 0 : commit();
  }
  if(portal && portal->nformats > 1 && portal->nformats != st->ntargets)
    return fail("08P01", "wrong number of result formats");
  if(st->kind == S_SELECT && describe)
    send_row_description(st, 0);
  if(tx_statement_start(session.db, tx) < 0)
    return -1;
  int n = execute(session.db, tx, st, params, send_row, &out);
  if(n < 0 || tx_statement_end(session.db, tx,
                               st->kind == S_SELECT ? 0 : n) < 0)
    return -1;
  if(!tx->block && last && commit() < 0)
    return -1;
  format_text(tag, tag_size, "%s %d", names[st->kind], n);
  return 0;
}

// Run a parsed statement and send everything but the error.  describe: send the
// row description as well.  last: an implicit transaction ends here.
static int
run_statement(struct statement *st, struct params *params,
              struct prepared *portal, int describe, int last)
{
  struct transaction *tx = &session.tx;
  char tag[32];
  if(tx->failed && st->kind != S_COMMIT && st->kind != S_ROLLBACK &&
     st->kind != S_ROLLBACK_TO)
    return fail("25P02", "current transaction is aborted, commands ignored until "
                         "end of transaction block");
  switch(st->kind){
  case S_EMPTY:
    send_empty('I');
    return 0;
  case S_BEGIN:
    if(tx->block)
      return fail("25001", "there is already a transaction in progress");
    begin();
    tx->block = 1;                // also turns an implicit one into a block
    if(st->isolation >= 0)
      tx->isolation = st->isolation;
    if(st->read_only >= 0)
      tx->read_only = st->read_only;
    strcpy(tag, "BEGIN");
    break;
  case S_COMMIT:
    strcpy(tag, tx->failed ? "ROLLBACK" : "COMMIT");
    if(tx->active && !tx->failed && commit() < 0)
      return -1;
    tx_end(session.db, tx);
    break;
  case S_ROLLBACK:
    tx_end(session.db, tx);
    strcpy(tag, "ROLLBACK");
    break;
  case S_SAVEPOINT:
  case S_ROLLBACK_TO:
  case S_RELEASE: {
    static char *words[] = { [S_SAVEPOINT] = "SAVEPOINT",
                             [S_ROLLBACK_TO] = "ROLLBACK TO SAVEPOINT",
                             [S_RELEASE] = "RELEASE SAVEPOINT" };
    if(!tx->block)
      return fail("25P01", "%s can only be used in transaction blocks",
                  words[st->kind]);
    if((st->kind == S_SAVEPOINT ? tx_savepoint(session.db, tx, st->savepoint) :
        st->kind == S_RELEASE ? tx_release(session.db, tx, st->savepoint) :
        tx_rollback_to(session.db, tx, st->savepoint)) < 0)
      return -1;
    strcpy(tag, st->kind == S_SAVEPOINT ? "SAVEPOINT" :
                st->kind == S_RELEASE ? "RELEASE" : "ROLLBACK");
    break;
  }
  case S_SET:
  case S_SET_TRANSACTION:
    if((st->kind == S_SET ? set_setting(st) : set_transaction(st)) < 0)
      return -1;
    strcpy(tag, "SET");
    break;
  case S_SHOW: {
    struct output out = { portal };
    if(make_show(st) < 0)
      return -1;
    if(describe)
      send_row_description(st, 0);
    send_row(&out, &st->targets[0].expr->value, 1);
    strcpy(tag, "SHOW");
    break;
  }
  case S_CREATE_TABLE:
  case S_DROP_TABLE:
  case S_CREATE_INDEX:
  case S_DROP_INDEX: {
    static char *tags[] = {
      [S_CREATE_TABLE] = "CREATE TABLE", [S_DROP_TABLE] = "DROP TABLE",
      [S_CREATE_INDEX] = "CREATE INDEX", [S_DROP_INDEX] = "DROP INDEX",
    };
    if(run_ddl(st) < 0)
      return -1;
    strcpy(tag, tags[st->kind]);
    break;
  }
  default:
    if(run_query(st, params, portal, describe, last, tag, sizeof(tag)) < 0)
      return -1;
  }
  send_tag(tag);
  return 0;
}

static void
start_scanner(struct scanner *sc, char *sql)
{
  preset();
  memset(sc, 0, sizeof(*sc));
  sc->start = sc->next = sql;
  scan_next(sc);
}

// ---- simple query ----

static void
simple_query(char *sql)
{
  struct scanner sc;
  int first = 1;
  TRACE(0, "%s", sql);
  start_scanner(&sc, sql);
  do {
    // Restart at the current token, so that every statement gets fresh memory.
    if(!first)
      start_scanner(&sc, sc.start + sc.token.position - 1);
    first = 0;
    no_params.count = no_params.bound = 0;
    memset(no_params.types, 0, sizeof(no_params.types));
    if(parse_statement(&sc, &statement) < 0 ||
       run_statement(&statement, &no_params, 0, 1,
                     sc.token.kind == T_END) < 0){
      report_error();             // the rest of the string is not run
      break;
    }
  } while(sc.token.kind != T_END);
  if(session.tx.active && !session.tx.block && commit() < 0)
    report_error();
}

// ---- extended query ----

static struct prepared **
find_prepared(char *name, int portal)
{
  struct prepared **p = &session.prepared;
  while(*p && ((*p)->portal != portal || strcmp((*p)->name, name) != 0))
    p = &(*p)->next;
  return p;
}

static void
drop_prepared(struct prepared **p)
{
  struct prepared *old = *p;
  if(old == 0)
    return;
  *p = old->next;
  free(old);
  session.nprepared--;
}

// Allocates name, text and extra bytes in one piece.  *data is the extra part.
static struct prepared *
add_prepared(char *name, char *sql, int portal, uint extra, char **data)
{
  uint n = strlen(name) + 1, m = strlen(sql) + 1;
  if(session.nprepared == MAX_PREPARED){
    fail("54000", "too many prepared statements");
    return 0;
  }
  struct prepared *p = malloc(sizeof(*p) + n + m + extra);
  if(p == 0){
    fail("53200", "out of memory");
    return 0;
  }
  memset(p, 0, sizeof(*p));
  p->portal = portal;
  p->name = (char *)(p + 1);
  p->sql = p->name + n;
  *data = p->sql + m;
  strcpy(p->name, name);
  strcpy(p->sql, sql);
  p->next = session.prepared;
  session.prepared = p;
  session.nprepared++;
  return p;
}

static int
parse_one(char *sql)
{
  struct scanner sc;
  start_scanner(&sc, sql);
  if(parse_statement(&sc, &statement) < 0)
    return -1;
  return sc.token.kind == T_END ? 0 :
         fail("42601", "cannot insert multiple commands into a prepared statement");
}

static int
malformed(void)
{
  return fail("08P01", "invalid message format");
}

static int
parse_message(uchar *p, uchar *end)
{
  static struct params params;
  char *name = pq_get_string(&p, end), *sql = pq_get_string(&p, end), *data;
  if(name == 0 || sql == 0 || p + 2 > end)
    return malformed();
  memset(&params, 0, sizeof(params));
  uint n = pq_get16(p);
  p += 2;
  if(p + n * 4 > end)
    return malformed();
  if(n > MAX_PARAMS)
    return fail("54000", "at most %d parameters", MAX_PARAMS);
  params.count = n;
  for(uint i = 0; i < n; i++, p += 4){
    uint32 type = pq_get32(p);
    if(type && !type_known(type))
      return fail("0A000", "parameter type %d is not supported", (int)type);
    params.types[i] = type == TYPE_UNKNOWN ? 0 : type;
  }
  if(parse_one(sql) < 0)
    return -1;
  if(session.tx.failed && statement.kind != S_COMMIT &&
     statement.kind != S_ROLLBACK && statement.kind != S_ROLLBACK_TO)
    return fail("25P02", "current transaction is aborted, commands ignored until "
                         "end of transaction block");
  // Check it, and find the types of the parameters.
  if(analyze(session.db, &statement, &params) < 0)
    return -1;
  struct prepared **old = find_prepared(name, 0);
  if(*old && name[0])
    return fail("42P05", "prepared statement \"%s\" already exists", name);
  drop_prepared(old);
  struct prepared *ps = add_prepared(name, sql, 0, 0, &data);
  if(ps == 0)
    return -1;
  ps->params = params;
  send_empty('1');
  return 0;
}

// See send_binary().
static int
bind_numeric(struct value *v, uchar *data, uint n)
{
  struct numeric a;
  memset(&a, 0, sizeof(a));
  uint digits = n < 8 ? 0 : pq_get16(data);
  int at = n < 8 ? 0 : (int)NUM_WHOLE - 1 - (short)pq_get16(data + 2);
  if(n < 8 || n != 8 + 2 * digits || pq_get16(data + 4) & ~0x4000)
    return fail("22P03", "incorrect binary data format");
  a.negative = pq_get16(data + 4) != 0;
  a.scale = pq_get16(data + 6) < NUM_SCALE ? pq_get16(data + 6) : NUM_SCALE;
  for(uint i = 0; i < digits; i++, at++){
    uint digit = pq_get16(data + 8 + 2 * i);
    if(digit > 9999)
      return fail("22P03", "incorrect binary data format");
    if(at < 0 && digit)
      return fail("22003", "value overflows numeric format");
    if(at >= 0 && at < (int)NUM_GROUPS)
      a.d[at] = digit;
  }
  return numeric_round(&a, a.scale) < 0 ? -1 : numeric_pack(&a, v);
}

static int
valid_datetime(struct value *v)
{
  int64 first = -730119, last = 2921939;          // years 1 to 9999
  if(v->type == TYPE_DATE)
    return v->number >= first && v->number <= last;
  if(v->type == TYPE_TIME)
    return v->number >= 0 && v->number <= DAY_US;
  if(v->type == TYPE_TIMESTAMP || v->type == TYPE_TIMESTAMPTZ)
    return v->number >= first * DAY_US && v->number < (last + 1) * DAY_US;
  return 1;
}

static int
bind_value(struct value *v, uint32 type, uchar *data, uint n, int binary)
{
  v->type = TYPE_UNKNOWN;         // converted when it is used
  v->text = (char *)data;
  v->length = n;
  if(!binary || type_category(type) == 'S')
    return 0;
  int width = type_width(type);
  if(type == TYPE_NUMERIC)
    return bind_numeric(v, data, n);
  if(width >= 0 && n != (uint)width)
    return fail("22P03", "incorrect binary data format");
  v->type = type;
  if(width < 0 || type == TYPE_UUID)
    return 0;
  if(n == 1)
    v->number = data[0] != 0;
  else if(n == 2)
    v->number = (short)pq_get16(data);
  else if(n == 4)
    v->number = (int)pq_get32(data);
  else
    v->number = (uint64)pq_get32(data) << 32 | pq_get32(data + 4);
  if(type == TYPE_FLOAT4){
    union { uint32 bits; float real; } f = { v->number };
    v->real = f.real;
  }
  if(!valid_datetime(v))
    return fail("22008", "date/time field value out of range");
  return 0;
}

static int
bind_message(uchar *p, uchar *end)
{
  uchar *formats, *data;
  uint nformats, n;
  char *name = pq_get_string(&p, end), *from = pq_get_string(&p, end);
  if(name == 0 || from == 0 || p + 2 > end)
    return malformed();
  struct prepared *ps = *find_prepared(from, 0);
  if(ps == 0)
    return fail("26000", "prepared statement \"%s\" does not exist", from);
  nformats = pq_get16(p);
  formats = p + 2;
  p = formats + nformats * 2;
  if(p + 2 > end)
    return malformed();
  n = pq_get16(p);
  p += 2;
  if(n != ps->params.count || (nformats > 1 && nformats != n))
    return fail("08P01", "bind message supplies %d parameters, but the prepared "
                         "statement requires %d", n, ps->params.count);
  struct prepared **old = find_prepared(name, 1);
  if(*old && name[0])
    return fail("42P03", "portal \"%s\" already exists", name);
  drop_prepared(old);
  uint left = end - p;
  struct prepared *portal = add_prepared(name, ps->sql, 1, left, (char **)&data);
  if(portal == 0)
    return -1;
  portal->params = ps->params;
  portal->params.bound = 1;
  memmove(data, p, left);
  p = data;
  end = data + left;
  for(uint i = 0; i < n; i++){
    struct value *v = &portal->params.values[i];
    if(end - p < 4)
      return malformed();
    uint32 length = pq_get32(p);
    p += 4;
    memset(v, 0, sizeof(*v));
    if(length == 0xffffffffU){
      v->null = 1;
      continue;
    }
    if(length > (uint64)(end - p))
      return malformed();
    int binary = nformats && pq_get16(formats + (nformats == 1 ? 0 : i * 2));
    if(bind_value(v, ps->params.types[i], p, length, binary) < 0)
      return -1;
    p += length;
  }
  if(end - p < 2)
    return malformed();
  portal->nformats = pq_get16(p);
  p += 2;
  if(portal->nformats > MAX_TARGETS || end - p < (long)portal->nformats * 2)
    return malformed();
  for(uint i = 0; i < portal->nformats; i++)
    portal->formats[i] = pq_get16(p + i * 2) != 0;
  send_empty('2');
  return 0;
}

static int
describe_message(uchar *p, uchar *end)
{
  int portal = *p++ == 'P';
  char *name = pq_get_string(&p, end);
  if(name == 0)
    return malformed();
  struct prepared *ps = *find_prepared(name, portal);
  if(ps == 0)
    return fail(portal ? "34000" : "26000", "\"%s\" does not exist", name);
  if(parse_one(ps->sql) < 0 ||
     analyze(session.db, &statement, &ps->params) < 0)
    return -1;
  if(statement.kind == S_SHOW && make_show(&statement) < 0)
    return -1;
  if(statement.explain && make_explain(&statement, &ps->params) < 0)
    return -1;
  if(!portal){
    pq_begin('t');
    pq_put16(ps->params.count);
    for(uint i = 0; i < ps->params.count; i++)
      pq_put32(ps->params.types[i]);
    pq_end();
  }
  if(statement.kind == S_SELECT || statement.kind == S_SHOW || statement.explain)
    send_row_description(&statement, portal ? ps : 0);
  else
    send_empty('n');
  return 0;
}

static int
execute_message(uchar *p, uchar *end)
{
  char *name = pq_get_string(&p, end);
  struct prepared *portal = name ? *find_prepared(name, 1) : 0;
  if(name == 0)
    return malformed();
  if(portal == 0)
    return fail("34000", "portal \"%s\" does not exist", name);
  TRACE(0, "%s", portal->sql);
  // A row limit is ignored: the client gets all rows at once.
  return parse_one(portal->sql) < 0 ? -1 :
         run_statement(&statement, &portal->params, portal, 0, 0);
}

static int
close_message(uchar *p, uchar *end)
{
  int portal = *p++ == 'P';
  char *name = pq_get_string(&p, end);
  if(name == 0)
    return malformed();
  drop_prepared(find_prepared(name, portal));
  send_empty('3');
  return 0;
}

static void
sync_message(void)
{
  if(session.tx.active && !session.tx.block && commit() < 0)
    report_error();
  session.skip = 0;
  if(session.tx.active)
    return;
  for(struct prepared **p = &session.prepared; *p; )
    if((*p)->portal)              // portals end with the transaction
      drop_prepared(p);
    else
      p = &(*p)->next;
}

// ---- a standby as a gateway ----
//
// See gateway.c.  In a cluster the messages of the extended protocol are kept
// until Sync or Flush, and then all of them run here or all of them go to the
// primary; a query string does one or the other as a whole.
//
// Here runs what only reads: SELECT without FOR UPDATE, SHOW, SET, and a
// transaction that BEGIN READ ONLY opened.  Everything else needs the primary,
// and so does all that follows a BEGIN that went there, up to its COMMIT.
//
// A statement that the primary has changed something for must be visible to
// the queries that this session runs here afterwards.  The primary says with
// every answer how far its log is committed (gw.seen), and a query waits until
// the pages of this node have that.

struct sent {                     // a message that went to the primary
  char type;
  int injected;                   // by us: the client is not told the answer
  uint offset;                    // in segment.data
  struct prepared *ps;            // an injected Parse: for this statement
};

static struct {
  uchar *data;                    // what the client sent since Sync or Flush:
  uint size, used;                //   type, length, body; and again
  struct sent *sent;
  uint nsent, max_sent;
} segment;

static struct {
  int in_tx;                      // the primary's session is inside BEGIN
  int unit;                       // the primary has a part of what the next Sync ends
  uint connection;                // gw_connection() of what follows
  uint32 isolation;               // what the primary's session has
  int read_only;
  uint64 seen;                    // the log below this has what this session did
} gw;

#define SEGMENT_MAX (4U * PQ_MAX_MESSAGE)
#define GW_RETRY_US (3UL * RAFT_ELECTION_US)

#define RELAY_OK     0
#define RELAY_ERROR  1            /* the primary said no, and the client knows */
#define RELAY_AGAIN  2            /* nothing was done, and the client knows nothing */
#define RELAY_LOST   (-1)

static int
gateway_on(void)
{
  return session.db->shm->cluster.enabled && !session.forwarded &&
         (session.gateway || gw.in_tx || gw.unit);
}

static int
this_is_primary(void)
{
  struct shm_state *s = session.db->shm;
  if(cluster_primary(s) != (int)s->cluster.file.self)
    return 0;
  gw_close();                     // what another node knew of this session is old
  return 1;
}

static int
statement_local(struct statement *st)
{
  switch(st->kind){
  case S_EMPTY: case S_SHOW: case S_SET: case S_SET_TRANSACTION:
  case S_COMMIT: case S_ROLLBACK:
  case S_SAVEPOINT: case S_ROLLBACK_TO: case S_RELEASE:
    return 1;
  case S_SELECT:
    return !st->for_update;
  case S_BEGIN:
    return st->read_only > 0 || (st->read_only < 0 && session.read_only);
  default:
    return st->explain != 0;
  }
}

#define SCAN_LOCAL 0              /* may all of them run on a standby? */
#define SCAN_COUNT 1              /* how many are there? */
#define SCAN_SET   2              /* do here what the SETs say */

// Go through the statements of a query string, as simple_query() does.
static int
scan_query(char *sql, int what)
{
  struct scanner sc;
  int first = 1, count = 0;
  start_scanner(&sc, sql);
  do {
    if(!first)
      start_scanner(&sc, sc.start + sc.token.position - 1);
    first = 0;
    if(parse_statement(&sc, &statement) < 0)
      return what == SCAN_COUNT ? 2 : 1;      // the error is the same on any node
    count++;
    if(what == SCAN_LOCAL && !statement_local(&statement))
      return 0;
    if(what == SCAN_SET && statement.kind == S_SET)
      set_setting(&statement);
    if(what == SCAN_SET && statement.kind == S_SET_TRANSACTION && statement.session)
      set_transaction(&statement);
  } while(sc.token.kind != T_END);
  return what == SCAN_COUNT ? count : 1;
}

static void
gateway_lost(void)
{
  gw_close();
  gw.in_tx = gw.unit = 0;
  fail("08007", "the connection to the primary was lost; whether the transaction "
                "was committed is not known");
  TRACE(0, "%s: %s", last_error.code, last_error.message);
  pq_error("ERROR", &last_error);
}

// A connection to the primary whose session there has this session's settings.
// 0, or as gw_open().
static int
gateway_connect(void)
{
  uchar b[8];
  int r = gw_open(session.db);
  if(r)
    return r;
  if(gw.connection != gw_connection()){
    gw.connection = gw_connection();
    gw.isolation = ~0U;
    for(struct prepared *p = session.prepared; p; p = p->next)
      p->remote = 0;
  }
  if(gw.isolation != session.isolation || gw.read_only != session.read_only){
    gw.isolation = session.isolation;
    gw.read_only = session.read_only;
    for(uint i = 0; i < 4; i++){
      b[i] = gw.isolation >> (24 - 8 * i);
      b[4 + i] = i == 3 && gw.read_only;
    }
    gw_put('g', b, 8);
  }
  return 0;
}

// Does the message answer one of this type for good?
static int
answers(char sent, char type)
{
  switch(sent){
  case 'P': return type == '1';
  case 'B': return type == '2';
  case 'C': return type == '3';
  case 'D': return type == 'T' || type == 'n';
  case 'E': return type == 'C' || type == 'I' || type == 's';
  }
  return 0;
}

// The primary has done what a message asked for: keep track of the prepared
// statements of its session.
static void
confirm(struct sent *x)
{
  uchar *p = segment.data + x->offset + 5, *end;
  uint n;
  char *data;
  if(x->injected)
    return;
  memmove(&n, segment.data + x->offset + 1, 4);
  end = p + n;
  if(x->type == 'C' && p < end && *p++ == 'S'){
    char *name = pq_get_string(&p, end);
    if(name)
      drop_prepared(find_prepared(name, 0));
  }
  if(x->type == 'P'){
    char *name = pq_get_string(&p, end), *sql = pq_get_string(&p, end);
    if(name == 0 || sql == 0 || p + 2 > end)
      return;
    drop_prepared(find_prepared(name, 0));
    struct prepared *ps = add_prepared(name, sql, 0, 0, &data);
    if(ps == 0)
      return;
    ps->remote = ps->remote_only = 1;
    n = pq_get16(p);
    for(uint i = 0; i < n && i < MAX_PARAMS && p + 6 + i * 4 <= end; i++){
      ps->params.types[i] = pq_get32(p + 2 + i * 4);
      ps->params.count = i + 1;
    }
  }
}

// Pass the primary's answers on to the client: with sync up to its
// ReadyForQuery, which is not passed on; else those to segment.sent[].  With
// again, an answer that says "I am not the primary" is kept back if nothing
// has reached the client yet: *held.
static int
relay(int sync, int again, struct error *held)
{
  struct sent *x = segment.sent, *end = x + segment.nsent;
  int failed = 0, retry = 0;
  char type;
  uchar *body;
  uint n;
  if(again)
    pq_hold();
  while(sync || (x < end && !failed)){
    if(gw_get(&type, &body, &n) < 0)
      return RELAY_LOST;
    if(type == 'l'){
      if(n == 8 && ((uint64)pq_get32(body) << 32 | pq_get32(body + 4)) > gw.seen)
        gw.seen = (uint64)pq_get32(body) << 32 | pq_get32(body + 4);
      continue;
    }
    if(type == 'Z'){
      gw.in_tx = n && body[0] != 'I' ? body[0] : 0;
      break;
    }
    if(type == 'E'){
      gw_error(body, n, held);
      TRACE(0, "the primary: %s: %s", held->code, held->message);
      failed = 1;
      retry = again && (strcmp(held->code, "25006") == 0 ||
                        strcmp(held->code, "57P03") == 0);
      if(!retry)
        pq_put_message(type, body, n);
      for(; x < end; x++)         // the primary skips the rest
        if(x->injected && x->ps)
          x->ps->remote = 0;
      continue;
    }
    if(x == end || !x->injected)
      pq_put_message(type, body, n);
    if(x < end && answers(x->type, type))
      confirm(x++);
  }
  if(retry && pq_drop() < 0){     // too late: a part of the answer has left
    pq_error("ERROR", held);
    retry = 0;
  }
  return retry ? RELAY_AGAIN : failed ? RELAY_ERROR : RELAY_OK;
}

static int
segment_room(void **buffer, uint *size, uint used, uint need)
{
  if(need <= *size)
    return 0;
  uint bigger = *size ? *size : 4096;
  while(bigger < need)
    bigger *= 2;
  void *new = malloc(bigger);
  if(new == 0)
    return -1;
  if(*buffer){
    memmove(new, *buffer, used);
    free(*buffer);
  }
  *buffer = new;
  *size = bigger;
  return 0;
}

static int
segment_add(char type, uchar *body, uint length)
{
  uint need = segment.used + 5 + length;
  if(need > SEGMENT_MAX ||
     segment_room((void **)&segment.data, &segment.size, segment.used, need) < 0)
    return fail("54000", "too many messages without Sync or Flush");
  segment.data[segment.used] = type;
  memmove(segment.data + segment.used + 1, &length, 4);
  memmove(segment.data + segment.used + 5, body, length);
  segment.used = need;
  return 0;
}

// The prepared statement that a message of the client is about, or 0.
static char *
message_statement(char type, uchar *p, uchar *end)
{
  if(type == 'B')
    return pq_get_string(&p, end) ? pq_get_string(&p, end) : 0;
  if((type == 'D' || type == 'C') && p < end && *p++ == 'S')
    return pq_get_string(&p, end);
  return 0;
}

// Has a message before this one made or removed the statement?
static int
touched_before(uint limit, char *name)
{
  uint n;
  for(uint at = 0; at < limit; at += 5 + n){
    uchar *p = segment.data + at + 5;
    char type = segment.data[at], *other;
    memmove(&n, segment.data + at + 1, 4);
    if(type == 'P')
      other = pq_get_string(&p, p + n);
    else if(type == 'C')
      other = message_statement(type, p, p + n);
    else
      continue;
    if(other && strcmp(other, name) == 0)
      return 1;
  }
  return 0;
}

// A statement that only the primary's session has had so far is one of this
// session too once it has been checked here.
static int
localize(struct prepared *ps)
{
  if(parse_one(ps->sql) < 0 || analyze(session.db, &statement, &ps->params) < 0)
    return -1;
  ps->remote_only = 0;
  return 0;
}

// May the messages run on this node?
static int
segment_local(void)
{
  uint n;
  if(gw.in_tx || gw.unit)
    return 0;
  if(segment.used == 0)           // a Sync or Flush with nothing before it
    return 1;
  int primary = this_is_primary() || session.tx.block;
  for(uint at = 0; at < segment.used; at += 5 + n){
    uchar *p = segment.data + at + 5, *end;
    char type = segment.data[at];
    memmove(&n, segment.data + at + 1, 4);
    end = p + n;
    if(type == 'P'){
      char *sql = pq_get_string(&p, end) ? pq_get_string(&p, end) : 0;
      if(!primary && sql && !scan_query(sql, SCAN_LOCAL))
        return 0;
      continue;
    }
    char *name = message_statement(type, p, end);
    struct prepared *ps = name && !touched_before(at, name) ? *find_prepared(name, 0) : 0;
    if(ps == 0)
      continue;
    if(type == 'C'){
      if(ps->remote && !primary)
        return 0;                 // the primary has to forget it as well
    } else if(ps->remote_only &&
              ((!primary && !scan_query(ps->sql, SCAN_LOCAL)) || localize(ps) < 0)){
      if(!primary)
        return 0;
      drop_prepared(find_prepared(name, 0));  // it is of no use any more
    }
  }
  return primary || cluster_wait_applied(session.db, gw.seen) == 0;
}

static struct sent *
segment_sent(char type, uint offset)
{
  if(segment_room((void **)&segment.sent, &segment.max_sent,
                  segment.nsent * sizeof(struct sent),
                  (segment.nsent + 1) * sizeof(struct sent)) < 0)
    return 0;
  struct sent *x = &segment.sent[segment.nsent++];
  memset(x, 0, sizeof(*x));
  x->type = type;
  x->offset = offset;
  return x;
}

// The primary's session does not have the statement, or has an old one of this
// name: give it ours first.
static void
inject(struct prepared *ps)
{
  uint n = strlen(ps->name) + 1, m = strlen(ps->sql) + 1, count = ps->params.count;
  uchar *body = malloc(1 + n + m + 2 + count * 4);
  struct sent *x;
  if(body == 0)
    return;
  if(ps->name[0] && (x = segment_sent('C', 0)) != 0){
    x->injected = 1;
    body[0] = 'S';
    memmove(body + 1, ps->name, n);
    gw_put('C', body, 1 + n);
  }
  if((x = segment_sent('P', 0)) == 0){
    free(body);
    return;
  }
  x->injected = 1;
  x->ps = ps;
  ps->remote = 1;
  memmove(body, ps->name, n);
  memmove(body + n, ps->sql, m);
  uchar *p = body + n + m;
  *p++ = count >> 8;
  *p++ = count;
  for(uint i = 0; i < count; i++, p += 4)
    for(uint j = 0; j < 4; j++)
      p[j] = ps->params.types[i] >> (24 - 8 * j);
  gw_put('P', body, p - body);
  free(body);
}

// Send the client's messages to the primary and pass its answers on.  1: this
// node is the primary now, and they run here.
static int
forward_segment(char last)
{
  uint64 start = clock_us();
  uint n, executes;
  for(;;){
    int fresh = !gw.in_tx && !gw.unit;        // the primary has nothing of this
    struct error held;
    if(fresh){
      int r = gateway_connect();
      if(r > 0)
        return 1;
      if(r < 0){
        report_error();
        session.skip = last != 'S';
        return 0;
      }
    }
    segment.nsent = executes = 0;
    for(uint at = 0; at < segment.used; at += 5 + n){
      uchar *body = segment.data + at + 5;
      char type = segment.data[at];
      memmove(&n, segment.data + at + 1, 4);
      char *name = type == 'C' ? 0 : message_statement(type, body, body + n);
      struct prepared *ps = name && !touched_before(at, name) ? *find_prepared(name, 0) : 0;
      if(ps && !ps->remote)
        inject(ps);
      executes += type == 'E';
      segment_sent(type, at);
      gw_put(type, body, n);
    }
    gw_put(last, 0, 0);
    TRACE(0, "%d messages to the primary", segment.nsent);
    memset(&held, 0, sizeof(held));
    strcpy(held.code, "08006");
    strcpy(held.message, "the primary cannot be reached");
    gw.unit = 1;
    int r = gw_send() < 0 ? (fresh ? RELAY_AGAIN : RELAY_LOST) :
            relay(last == 'S', fresh && last == 'S' && executes <= 1, &held);
    if(r == RELAY_AGAIN){
      gw_close();
      gw.unit = 0;
      if(clock_us() - start < GW_RETRY_US){
        usleep(RAFT_ELECTION_US / 20);
        continue;
      }
      pq_error("ERROR", &held);
      session.skip = last != 'S';
      return 0;
    }
    if(r == RELAY_LOST)
      gateway_lost();
    if(r != RELAY_OK && last != 'S')
      session.skip = 1;
    if(last == 'S')
      gw.unit = 0;
    return 0;
  }
}

// The messages up to a Sync ('S') or a Flush ('H') are here.
static int
run_segment(char last)
{
  int here = 0;
  uint n;
  if(!session.skip)
    here = segment_local() || forward_segment(last);
  for(uint at = 0; here && at < segment.used && !session.skip; at += 5 + n){
    uchar *body = segment.data + at + 5;
    memmove(&n, segment.data + at + 1, 4);
    if(handle_message(segment.data[at], body, body + n) < 0){
      report_error();
      session.skip = 1;
    }
  }
  segment.used = 0;
  if(last != 'S')
    return pq_flush();
  if(gw.unit){                    // the primary has to end its part
    struct error held;
    segment.nsent = 0;
    gw_put('S', 0, 0);
    if(gw_send() < 0 || relay(1, 0, &held) == RELAY_LOST)
      gateway_lost();
    gw.unit = 0;
  }
  sync_message();
  return send_ready();
}

static void
gateway_query(char *sql)
{
  uint64 start = clock_us();
  if(!gw.in_tx && !gw.unit &&
     (this_is_primary() || session.tx.block ||
      (scan_query(sql, SCAN_LOCAL) &&
       cluster_wait_applied(session.db, gw.seen) == 0))){
    simple_query(sql);
    return;
  }
  int one = scan_query(sql, SCAN_COUNT) == 1;
  for(;;){
    int fresh = !gw.in_tx && !gw.unit;
    struct error held;
    if(fresh){
      int r = gateway_connect();
      if(r > 0)
        simple_query(sql);
      if(r < 0)
        report_error();
      if(r)
        return;
    }
    TRACE(0, "to the primary: %s", sql);
    segment.nsent = 0;
    gw_put('Q', sql, strlen(sql) + 1);
    memset(&held, 0, sizeof(held));
    strcpy(held.code, "08006");
    strcpy(held.message, "the primary cannot be reached");
    int r = gw_send() < 0 ? (fresh ? RELAY_AGAIN : RELAY_LOST) :
            relay(1, fresh && one, &held);
    gw.unit = 0;
    if(r == RELAY_AGAIN){
      gw_close();
      if(clock_us() - start < GW_RETRY_US){
        usleep(RAFT_ELECTION_US / 20);
        continue;
      }
      pq_error("ERROR", &held);
    }
    if(r == RELAY_LOST)
      gateway_lost();
    if(r == RELAY_OK){            // its session has new settings: so has this one
      scan_query(sql, SCAN_SET);
      gw.isolation = session.isolation;
      gw.read_only = session.read_only;
    }
    return;
  }
}

static char
gateway_status(void)
{
  return gw.in_tx;
}

// ---- connection ----

#define SSL_REQUEST    80877103U
#define GSS_REQUEST    80877104U
#define CANCEL_REQUEST 80877102U
#define PROTOCOL_3     196608U

static int
start_session(struct database *db)
{
  static struct { char *name, *value; } parameters[] = {
    { "server_version", "16.0-mygres" }, { "server_encoding", "UTF8" },
    { "client_encoding", "UTF8" }, { "DateStyle", "ISO, MDY" },
    { "TimeZone", "UTC" }, { "integer_datetimes", "on" },
    { "standard_conforming_strings", "on" },
  };
  char user[64] = "";
  uchar *p;
  uint length;
  for(;;){
    if(pq_startup_packet(&p, &length) < 0 || length < 4)
      return -1;
    uint32 code = pq_get32(p);
    if(code == PROTOCOL_3)
      break;
    if(code == SSL_REQUEST || code == GSS_REQUEST){
      if(pq_write_byte('N') < 0)
        return -1;
      continue;
    }
    if(code != CANCEL_REQUEST){
      fail("08P01", "only protocol 3.0 is supported");
      pq_error("FATAL", &last_error);
      pq_flush();
    }
    return -1;
  }
  uchar *end = p + length;
  p += 4;
  while(p < end && *p){
    char *name = pq_get_string(&p, end), *value = pq_get_string(&p, end);
    if(name && value && strcmp(name, "user") == 0 && strlen(value) < sizeof(user))
      strcpy(user, value);
  }
  if(authenticate(db, user) < 0)
    return -1;
  for(uint i = 0; i < sizeof(parameters) / sizeof(parameters[0]); i++){
    pq_begin('S');
    pq_put_string(parameters[i].name);
    pq_put_string(parameters[i].value);
    pq_end();
  }
  pq_begin('K');
  pq_put32(getpid());
  pq_put32(0);                    // cancelling is not supported
  pq_end();
  return send_ready();
}

static int
handle_message(char type, uchar *body, uchar *end)
{
  switch(type){
  case 'P': return parse_message(body, end);
  case 'B': return bind_message(body, end);
  case 'D': return describe_message(body, end);
  case 'E': return execute_message(body, end);
  case 'C': return close_message(body, end);
  }
  return fail("0A000", "message type is not supported");
}

// Serve the connection until the client leaves.
static void
serve(void)
{
  uchar *body;
  uint length;
  char type;
  while(pq_message(&type, &body, &length) == 0 && type != 'X'){
    if(type == 'g' && session.forwarded){     // gateway_connect()
      if(length == 8){
        session.isolation = pq_get32(body) & 3;
        session.read_only = pq_get32(body + 4) != 0;
      }
      continue;
    }
    if(gateway_on()){
      if(type == 'Q'){
        if(segment.used && run_segment('H') < 0)
          break;
        session.skip = 0;
        gateway_query((char *)body);
        if(send_ready() < 0)
          break;
      } else if(type == 'S' || type == 'H'){
        if(run_segment(type) < 0)
          break;
      } else if(!session.skip && segment_add(type, body, length) < 0){
        report_error();
        session.skip = 1;
        segment.used = 0;
      }
      continue;
    }
    if(type == 'S')
      sync_message();
    if(type == 'Q'){
      session.skip = 0;
      simple_query((char *)body);
    }
    if(type == 'S' || type == 'Q'){
      if(send_ready() < 0)
        break;
    } else if(type == 'H'){
      if(pq_flush() < 0)
        break;
    } else if(!session.skip && handle_message(type, body, body + length) < 0){
      report_error();
      session.skip = 1;
    }
  }
  tx_end(session.db, &session.tx);  // a lost connection rolls back
  gw_close();                     // and so does the primary, for its part
}

void
postgres_main(struct database *db, int fd)
{
  pq_init(fd);
  session.db = db;
  session.gateway = 1;
  trace_start(db, "backend", db->self);
  if(start_session(db) == 0)
    serve();
}

static int
forwarded_alive(void)
{
  return cluster_link_ok(session.db->shm, session.peer);
}

// Serve the backend of another node that has a client with statements for the
// primary: gateway.c.  The client has logged in there.  The node may disappear
// with a transaction open here, so this does not wait for it for ever.
void
postgres_forwarded(struct database *db, int fd, uint peer)
{
  pq_init(fd);
  pq_watch(forwarded_alive);
  session.db = db;
  session.forwarded = 1;
  session.peer = peer;
  trace_start(db, "backend", db->self);
  if(send_ready() == 0)
    serve();
}
