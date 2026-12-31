#ifndef MYGRES_NODES_H
#define MYGRES_NODES_H

// Values, expressions and statements: what the parser hands to the executor.
// All of it is private to one backend and allocated with palloc().

// Types are named by their PostgreSQL OIDs, which clients expect.  See the table
// in utils/value.c.
#define TYPE_BOOL        16U
#define TYPE_BYTEA       17U
#define TYPE_INT8        20U
#define TYPE_INT2        21U
#define TYPE_INT4        23U
#define TYPE_TEXT        25U
#define TYPE_FLOAT4      700U
#define TYPE_FLOAT8      701U
#define TYPE_UNKNOWN     705U     /* a quoted literal, NULL or $n so far */
#define TYPE_BPCHAR      1042U    /* char(n), filled up with blanks */
#define TYPE_VARCHAR     1043U
#define TYPE_DATE        1082U    /* days since 2000-01-01 */
#define TYPE_TIME        1083U    /* microseconds */
#define TYPE_TIMESTAMP   1114U    /* microseconds since 2000-01-01 */
#define TYPE_TIMESTAMPTZ 1184U    /* the same, in UTC */
#define TYPE_NUMERIC     1700U
#define TYPE_UUID        2950U

struct value {
  uint32 type;
  int null;
  uint length;                    // of text, which has no terminating zero
  union {
    int64 number;                 // integers, boolean, date and time
    double real;                  // both floating point types
  };
  char *text;                     // the others; numeric is packed
};

// A number of base 10000 digits with a fixed point after the first 32.
#define NUM_WHOLE  32U
#define NUM_GROUPS 48U
#define NUM_SCALE  64U            /* decimal digits after the point */
#define NUM_WIDTH  208U           /* enough for the text of any number */

struct numeric {
  int negative;
  int scale;                      // decimal digits shown after the point
  int d[NUM_GROUPS];
};

// ---- scan.c ----

enum token_kind {
  T_END, T_NAME, T_NUMBER, T_STRING, T_PARAM, T_SYMBOL,
  T_DECIMAL,                      // a number with a point or an exponent
  T_NE = 256, T_LE, T_GE, T_CONCAT, T_CAST,     // symbols of two characters
};

struct token {
  int kind;
  int symbol;                     // T_SYMBOL: the character, or one of the above
  int quoted;                     // T_NAME written as "name"
  uint position;                  // in the query, from 1
  uint length;
  char *text;                     // names in lower case unless quoted
};

struct scanner {
  char *start;
  char *next;
  struct token token;             // the one to look at now
  int failed;
};

int scan_next(struct scanner *sc);

// ---- expressions ----

enum expr_kind {
  E_CONST, E_PARAM, E_COLUMN, E_NOT, E_NEGATE, E_IS_NULL, E_BINARY, E_CAST,
  E_FUNCTION, E_AGGREGATE,
  E_GROUP,                        // the value of a GROUP BY item, for its group
  E_SUBQUERY,                     // op: 's' its one value, 'e' EXISTS, 'i' IN
  E_OUTER,                        // a column of a query around this one; op:
                                  // how many queries further out
  E_HOLD,                         // x IN (SELECT ...): the value that x is
                                  // compared with at the moment
};

// Operators: a character, a token kind above, or one of these.
#define OPERATOR_AND  300
#define OPERATOR_OR   301
#define OPERATOR_LIKE 302

struct expr {
  uchar kind;
  uchar depth;                    // of the tree; bounds the recursion
  int op;
  uint32 type;                    // set by analyze.c
  int typmod;                     // length limit, or -1
  int index;                      // column, parameter from 0, or aggregate
  uint position;
  char *name;                     // column or function
  struct value value;             // E_CONST
  struct expr *left, *right, *third;
  struct subquery *sub;           // E_SUBQUERY.  IN: left is "x = E_HOLD"
};

#define MAX_TARGETS    24U
#define MAX_ORDER      4U
#define MAX_GROUP      8U
#define MAX_FROM       4U         /* tables in FROM */
#define MAX_SUBQUERIES 8U         /* directly in one query */
#define MAX_NESTING    2U         /* subqueries in subqueries */
#define MAX_AGGREGATES 16U
#define MAX_PARAMS     32U

enum statement_kind {
  S_EMPTY, S_SELECT, S_INSERT, S_UPDATE, S_DELETE, S_CREATE_TABLE, S_DROP_TABLE,
  S_CREATE_INDEX, S_DROP_INDEX, S_BEGIN, S_COMMIT, S_ROLLBACK, S_SET, S_SET_TRANSACTION, S_SHOW,
  S_SAVEPOINT, S_ROLLBACK_TO, S_RELEASE,
};

struct target {
  char *name;
  struct expr *expr;
};

struct insert_row {
  struct expr *values[MAX_COLUMNS];
  uint count;
  struct insert_row *next;
};

struct order_by {
  struct expr *expr;
  int descending;
};

// A table after the first in FROM.
struct join {
  char *table_name;
  char *alias;                    // what the statement calls it, or 0
  struct table_def table;
  int left;                       // LEFT JOIN: rows without a partner here stay
  struct expr *on;                // 0: every row is a partner
};

// The columns of all tables of a statement are numbered through: table r has
// ROW_VALUES numbers from r * ROW_VALUES.  An E_COLUMN has such a number, and
// the executor keeps the current row of each table at that place.
//
// After the columns of the table come the system columns, which every table has
// and SELECT * leaves out:
//
//   xmin   the transaction that wrote this version of the row; 0 if it has not
//          been committed yet
//   ctid   where the version is in the heap: (page,slot).  NULL if it is not
//          there: not committed yet, or an old version that only undo[] has
#define SYSTEM_XMIN     0U
#define SYSTEM_CTID     1U
#define SYSTEM_COLUMNS  2U
#define ROW_VALUES      (MAX_COLUMNS + SYSTEM_COLUMNS)
#define COLUMN_TABLE(n) ((uint)(n) / ROW_VALUES)
#define COLUMN_OF(n)    ((uint)(n) % ROW_VALUES)

struct statement {
  enum statement_kind kind;
  char *table_name;               // 0: SELECT without FROM
  char *alias;
  struct table_def table;         // from the catalog; CREATE TABLE: the new one
  struct join joins[MAX_FROM - 1];
  uint njoins;
  int if_exists;                  // IF EXISTS or IF NOT EXISTS
  char *index_name;               // CREATE and DROP INDEX; 0: choose one
  int unique;
  int explain;                    // EXPLAIN before the statement

  uint ntargets;                  // SELECT list, or UPDATE ... SET
  int star;                       // SELECT *
  struct target targets[MAX_TARGETS];
  int columns[MAX_TARGETS];       // INSERT and UPDATE: column of each value
  uint ncolumns;
  char *column_names[MAX_COLUMNS]; // INSERT INTO t (...)
  struct insert_row *rows;
  struct expr *where;
  struct order_by order[MAX_ORDER];
  uint norder;
  struct expr *limit, *offset;
  int for_update;
  struct expr *aggregates[MAX_AGGREGATES];
  uint naggregates;
  int distinct;                   // SELECT DISTINCT: group by the whole list
  struct expr *group[MAX_GROUP];
  uint ngroup;
  struct expr *having;
  int grouped;                    // rows are groups: any of the above
  struct subquery *subs[MAX_SUBQUERIES]; // those that its expressions contain
  uint nsubs;
  uint system;                    // system columns used: a bit for each
  char *savepoint;                // SAVEPOINT, ROLLBACK TO, RELEASE

  int isolation;                  // BEGIN, SET: level, or -1 if not named
  int read_only;                  // or -1
  int session;                    // SET: for later transactions too
  char *setting;                  // SET, SHOW
  struct value setting_value;
};

// A query inside an expression.
//
// If it uses nothing from the queries around it, it has one result for the whole
// statement, which is computed before the statement starts (PostgreSQL: an
// InitPlan).  Else it is correlated, and is run again every time its value is
// asked for, with the rows that the outer queries are at (a SubPlan).
struct subquery {
  struct statement st;
  struct expr *expr;              // the E_SUBQUERY that it belongs to
  int correlated;
  uint last_table;                // of the tables of the query directly around
                                  // it, the last one that it uses
  struct expr *hold;              // IN
  // For the executor.
  int done;                       // not correlated: the result is here
  struct value result;
  struct value *values;           // IN: all values of the query
  uint nvalues, size;
};

struct params {
  uint count;
  uint32 types[MAX_PARAMS];       // 0 until the analysis finds out
  int bound;                      // values are there
  struct value values[MAX_PARAMS];
};

// ---- utils/value.c ----

uint64 order_key(int64 n);
int64 order_key_number(uint64 key);
int row_encode(struct table_def *t, struct value *values, struct db_row *row);
void row_decode(struct table_def *t, struct db_row *row, struct value *values);
int type_known(uint32 type);
int type_width(uint32 type);
int type_category(uint32 type);
int type_is_key(uint32 type);
int is_real(uint32 type);
char *type_name(uint32 type);
int value_cast(struct value *v, uint32 type, struct value *out);
int value_fit(struct value *v, int typmod, int explicit, struct value *out);
int value_text(struct value *v, char **text);
int value_compare(struct value *a, struct value *b);
uint64 value_key(struct value *v);
uint64 value_hash(struct value *v);

// ---- utils/numeric.c, float.c, datetime.c ----

int numeric_parse(char *text, uint n, struct numeric *out);
uint numeric_format(struct numeric *a, char *out);
int numeric_pack(struct numeric *a, struct value *out);
void numeric_unpack(struct value *v, struct numeric *out);
void numeric_from_int(int64 n, struct numeric *out);
int numeric_to_int(struct numeric *a, int64 *out);
int numeric_round(struct numeric *a, int scale);
int numeric_compare(struct numeric *a, struct numeric *b);
int numeric_arithmetic(int op, struct numeric *a, struct numeric *b,
                       struct numeric *out);

int real_parse(char *text, uint n, uint32 type, double *out);
uint real_format(double v, uint32 type, char *out);
uint real_format_digits(double v, uint32 type, uint digits, char *out);

int datetime_parse(char *text, uint n, uint32 type, int64 *out);
uint datetime_format(int64 v, uint32 type, char *out);
#define DAY_US 86400000000L

// ---- parser/ ----

int parse_statement(struct scanner *sc, struct statement *st);
int syntax_error(struct scanner *sc);
int analyze(struct database *db, struct statement *st, struct params *params);

// What an expression is evaluated against.
struct context {
  struct params *params;
  struct value *columns;
  struct value *aggregates;
  struct value *group;            // values of the GROUP BY items
  int dry;                        // planning for EXPLAIN: no rows to look at
  struct context *outer;          // in a subquery: of the query around it
  struct database *db;            // to run subqueries
  struct transaction *tx;
};

// ---- optimizer/ ----

// A plan is a tree of nodes.  Each node hands rows to the one above it, one row
// per call, and asks the one below it for rows when it needs some: the iterator
// model of PostgreSQL's executor.  Which nodes there are and how they are stacked
// is decided once, before the first row, by the planner.
//
//   Limit            stops asking after so many rows
//   LockRows         SELECT ... FOR UPDATE
//   Sort             has to see every row before it gives the first
//   Aggregate        count(*) and the like: all rows in, one row out
//   HashAggregate    GROUP BY: all rows in, one row out for each group
//   Nested Loop      a join: for each row from the first node below, all rows
//                    from the second that go with it
//   Seq Scan         reads the table
//   Index Scan       reads the ranges of an index that the condition allows
//   Result           one row from nothing: SELECT without FROM
//   Insert, Update, Delete
enum plan_kind {
  P_RESULT, P_SCAN, P_NEST_LOOP, P_LOCK_ROWS, P_AGGREGATE, P_SORT, P_LIMIT,
  P_MODIFY,
};

#define MAX_RANGES 40U            /* as many as an IN list can have values */

struct span {
  uint64 lo, hi;                  // both included
};

struct plan {
  enum plan_kind kind;
  struct plan *child;
  struct plan *inner;             // P_NEST_LOOP: read again for each row of child
  int left_join;                  //   LEFT JOIN
  uint rel;                       // P_SCAN, P_NEST_LOOP: the table read or added
  struct expr **quals;            // conditions that a row of this node must meet
  uint nquals;

  // P_SCAN: where to look.  The conditions are still checked for every row.
  uint32 table;
  uint32 column;                  // 0: keys of rows; else values in an index
  int depends;                    // the ranges depend on the rows of other tables
  uint nspans;                    // ascending and apart; 0: no row can match
  struct span spans[MAX_RANGES];
  int nulls;                      // and the rows where the column is NULL
  int first_rows;                 // whoever asks may stop early: read in pieces

  // What the executor keeps while the plan runs.  PostgreSQL has a second tree
  // for this, the PlanState nodes, because it may run one plan many times.
  int started, done;
  int matched;                    // P_NEST_LOOP: the row of child has a partner
  struct rowset set;              // P_SCAN: what the table gave
  uint span;                      // P_SCAN: the one being read
  uint64 resume;                  //   and the key to go on from
  uint64 piece;                   //   rows to ask for next
  struct db_row **rows;           // P_SCAN, P_SORT: rows fetched
  uint nrows, next;
  uint *order;                    // P_SORT: row numbers, sorted
  int project;                    //   keep the values of the SELECT list, not rows
  struct value **tuples;          //   those values, for each row
  struct group **slots;           // P_AGGREGATE: hash table of the groups
  uint nslots, ngroups;
  struct group *first, *last;     //   in the order they were first seen
  struct group *current;          //   the next one to give out
  uint64 skip, left;              // P_LIMIT: rows still to drop, and to give
};

struct table_def *statement_table(struct statement *st, uint rel);
int plan_statement(struct statement *st, struct context *c, struct plan **plan);
int plan_ranges(struct statement *st, struct context *c, struct plan *scan);
int explain_plan(struct statement *st, struct context *c, struct plan *plan,
                 char **lines, uint max);

// ---- executor/ ----

int evaluate(struct context *c, struct expr *e, struct value *out);
int subquery_value(struct context *c, struct expr *e, struct value *out);
int arithmetic(int op, struct value *a, struct value *b, struct value *out);

// Called for each result row.
typedef int (*row_sink)(void *arg, struct value *values, uint count);

// Returns the number of rows returned or changed, or -1.
int execute(struct database *db, struct transaction *tx, struct statement *st,
            struct params *params, row_sink sink, void *arg);

#endif
