#ifndef MYGRES_NODES_H
#define MYGRES_NODES_H

// Values, expressions and statements: what the parser hands to the executor.
// All of it is private to one backend and allocated with palloc().

// Types are named by their PostgreSQL OIDs, which clients expect.
#define TYPE_BOOL    16U
#define TYPE_INT8    20U
#define TYPE_INT2    21U          /* parameters only */
#define TYPE_INT4    23U
#define TYPE_TEXT    25U
#define TYPE_UNKNOWN 705U         /* a quoted literal, NULL or $n so far */
#define TYPE_VARCHAR 1043U        /* the same as text */

struct value {
  uint32 type;
  int null;
  uint length;                    // of text, which has no terminating zero
  int64 number;                   // also boolean
  char *text;
};

// ---- scan.c ----

enum token_kind {
  T_END, T_NAME, T_NUMBER, T_STRING, T_PARAM, T_SYMBOL,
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
  int index;                      // column, parameter from 0, or aggregate
  uint position;
  char *name;                     // column or function
  struct value value;             // E_CONST
  struct expr *left, *right, *third;
};

#define MAX_TARGETS    24U
#define MAX_ORDER      4U
#define MAX_AGGREGATES 8U
#define MAX_PARAMS     32U

enum statement_kind {
  S_EMPTY, S_SELECT, S_INSERT, S_UPDATE, S_DELETE, S_CREATE_TABLE, S_DROP_TABLE,
  S_BEGIN, S_COMMIT, S_ROLLBACK, S_SET, S_SET_TRANSACTION, S_SHOW,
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

struct statement {
  enum statement_kind kind;
  char *table_name;               // 0: SELECT without FROM
  struct table_def table;         // from the catalog; CREATE TABLE: the new one
  int if_exists;                  // IF EXISTS or IF NOT EXISTS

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

  int isolation;                  // BEGIN, SET: level, or -1 if not named
  int read_only;                  // or -1
  int session;                    // SET: for later transactions too
  char *setting;                  // SET, SHOW
  struct value setting_value;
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
char *type_name(uint32 type);
int value_cast(struct value *v, uint32 type, struct value *out);
int value_text(struct value *v, char *buffer, char **text);
int value_compare(struct value *a, struct value *b);

// ---- parser/ ----

int parse_statement(struct scanner *sc, struct statement *st);
int syntax_error(struct scanner *sc);
int analyze(struct database *db, struct statement *st, struct params *params);

// ---- executor/ ----

// What an expression is evaluated against.
struct context {
  struct params *params;
  struct value *columns;
  struct value *aggregates;
};

int evaluate(struct context *c, struct expr *e, struct value *out);

// Called for each result row.
typedef int (*row_sink)(void *arg, struct value *values, uint count);

// Returns the number of rows returned or changed, or -1.
int execute(struct database *db, struct transaction *tx, struct statement *st,
            struct params *params, row_sink sink, void *arg);

#endif
