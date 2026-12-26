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
} session;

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
  if(strcmp(st->setting, "trace") == 0){      // of the whole server
    struct value *v = &st->setting_value;
    int on = v->length == 2 && memcmp(v->text, "on", 2) == 0;
    if(!on && (v->length != 3 || memcmp(v->text, "off", 3) != 0))
      return fail("22023", "trace is either on or off");
    session.db->shm->trace = on;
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

static int
make_explain(struct statement *st, struct params *params)
{
  static char plan[160];
  if(params->count && !params->bound)
    plan[0] = 0;                  // only described so far
  else if(explain_scan(session.db, st, params, plan, sizeof(plan)) < 0)
    return -1;
  return select_text(st, "QUERY PLAN", plan);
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
  for(uint i = 0; i < sizeof(fixed) / sizeof(fixed[0]); i++)
    if(strcmp(st->setting, fixed[i].name) == 0)
      value = fixed[i].value;
  // How a client finds the primary of a cluster.
  int cluster = strcmp(st->setting, "cluster") == 0;
  if(cluster || strcmp(st->setting, "transaction_read_only") == 0){
    static char text[160];
    static char *role[] = { "standby", "candidate", "primary" };
    struct shm_state *s = session.db->shm;
    struct cluster_state *c = &s->cluster;
    shared_lock(&s->lock);
    value = c->enabled && !c->writable ? "on" : "off";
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
    if(send_row(&out, &st->targets[0].expr->value, 1) < 0)
      return -1;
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
  if(tx->failed && st->kind != S_COMMIT && st->kind != S_ROLLBACK)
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
     statement.kind != S_ROLLBACK)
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

// Serve one connection until the client leaves.
void
postgres_main(struct database *db, int fd)
{
  uchar *body;
  uint length;
  char type;
  pq_init(fd);
  session.db = db;
  trace_start(db, "backend", db->self);
  if(start_session(db) < 0)
    return;
  while(pq_message(&type, &body, &length) == 0 && type != 'X'){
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
  tx_end(db, &session.tx);        // a lost connection rolls back
}
