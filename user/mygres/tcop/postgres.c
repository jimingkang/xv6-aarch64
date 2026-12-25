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
    pq_put16(type == TYPE_BOOL ? 1 : type == TYPE_INT4 ? 4 :
             type == TYPE_INT8 ? 8 : 0xffff);
    pq_put32(0xffffffffU);
    pq_put16(binary_column(portal, i));
  }
  pq_end();
}

static int
send_row(void *arg, struct value *values, uint count)
{
  struct output *out = arg;
  pq_begin('D');
  pq_put16(count);
  for(uint i = 0; i < count; i++){
    struct value *v = &values[i];
    char buffer[24], *text;
    if(v->null){
      pq_put32(0xffffffffU);
      continue;
    }
    if(binary_column(out->portal, i) && v->type != TYPE_TEXT){
      pq_put32(v->type == TYPE_BOOL ? 1 : v->type == TYPE_INT4 ? 4 : 8);
      if(v->type == TYPE_INT8)
        pq_put64(v->number);
      else if(v->type == TYPE_INT4)
        pq_put32(v->number);
      else {
        char byte = v->number;
        pq_put_bytes(&byte, 1);
      }
      continue;
    }
    uint n = value_text(v, buffer, &text);
    pq_put32(n);
    pq_put_bytes(text, n);
  }
  pq_end();
  return 0;
}

static void
send_tag(char *tag)
{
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
  return pq_flush();
}

// Report last_error.  Inside BEGIN the transaction fails with it.
static void
report_error(void)
{
  struct error e = last_error;
  struct transaction *tx = &session.tx;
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
  if(!current && strcmp(st->setting, "default_transaction_isolation") != 0)
    return 0;                     // clients set many that do not matter here
  st->session = !current;
  st->isolation = isolation_value(&st->setting_value);
  return st->isolation < 0 ? -1 : set_transaction(st);
}

// SHOW is a SELECT of one constant.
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
  if(value == 0)
    return fail("42704", "unrecognized configuration parameter \"%s\"",
                st->setting);
  struct expr *e = palloc(sizeof(*e));
  if(e == 0)
    return -1;
  e->kind = E_CONST;
  e->type = e->value.type = TYPE_TEXT;
  e->value.text = value;
  e->value.length = strlen(value);
  st->ntargets = 1;
  st->targets[0].name = st->setting;
  st->targets[0].expr = e;
  return 0;
}

// ---- running a statement ----

// CREATE and DROP TABLE commit on their own.
static int
run_ddl(struct statement *st)
{
  struct database *db = session.db;
  struct transaction *tx = &session.tx;
  struct table_def old;
  if(tx->block)
    return fail("25001", "%s TABLE cannot run inside a transaction block",
                st->kind == S_CREATE_TABLE ? "CREATE" : "DROP");
  if(tx->active && commit() < 0)
    return -1;
  int exists = catalog_get(db, st->table_name, &old) == 0;
  if(st->if_exists && exists == (st->kind == S_CREATE_TABLE))
    return 0;
  if(!exists && st->kind == S_DROP_TABLE)
    return -1;
  tx_begin(db, tx, ISO_READ_COMMITTED);
  tx->read_only = session.read_only;
  int r = st->kind == S_CREATE_TABLE ? catalog_create(db, tx, &st->table) :
                                       catalog_drop(db, tx, &old);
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
    if(run_ddl(st) < 0)
      return -1;
    strcpy(tag, st->kind == S_CREATE_TABLE ? "CREATE TABLE" : "DROP TABLE");
    break;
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
    if(type && type != TYPE_BOOL && type != TYPE_INT2 && type != TYPE_INT4 &&
       type != TYPE_INT8 && type != TYPE_TEXT && type != TYPE_VARCHAR &&
       type != TYPE_UNKNOWN)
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

static int
bind_value(struct value *v, uint32 type, uchar *data, uint n, int binary)
{
  v->type = TYPE_UNKNOWN;         // converted when it is used
  v->text = (char *)data;
  v->length = n;
  if(!binary || type == TYPE_TEXT || type == TYPE_VARCHAR)
    return 0;
  uint width = type == TYPE_BOOL ? 1 : type == TYPE_INT2 ? 2 :
               type == TYPE_INT4 ? 4 : 8;
  if(n != width)
    return fail("22P03", "incorrect binary data format");
  v->type = type == TYPE_INT2 ? TYPE_INT4 : type;
  if(n == 1)
    v->number = data[0] != 0;
  else if(n == 2)
    v->number = (short)pq_get16(data);
  else if(n == 4)
    v->number = (int)pq_get32(data);
  else
    v->number = (uint64)pq_get32(data) << 32 | pq_get32(data + 4);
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
  if(!portal){
    pq_begin('t');
    pq_put16(ps->params.count);
    for(uint i = 0; i < ps->params.count; i++)
      pq_put32(ps->params.types[i]);
    pq_end();
  }
  if(statement.kind == S_SELECT || statement.kind == S_SHOW)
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
