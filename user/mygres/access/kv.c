#include "user/mygres/mygres.h"
#include "user/mygres/nodes.h"

// Key-value access to the table kv, for the command line.

static struct table_def kv;

static struct db_row *
kv_encode(int key, int64 value)
{
  static uint64 buffer[16];
  struct db_row *row = (struct db_row *)buffer;
  struct value v[2] = { { TYPE_INT4, 0, 0, { key }, 0 },
                        { TYPE_INT8, 0, 0, { value }, 0 } };
  catalog_builtin(KV_TABLE, &kv);
  row->table = KV_TABLE;
  row->key = order_key(key);
  row_encode(&kv, v, row);
  return row;
}

static int64
kv_value(struct db_row *row)
{
  struct value v[MAX_COLUMNS];
  catalog_builtin(KV_TABLE, &kv);
  row_decode(&kv, row, v);
  return v[1].number;
}

static int
kv_read(struct database *db, struct key_range *range, struct rowset *rows)
{
  static struct transaction tx;
  tx_begin(db, &tx, ISO_READ_COMMITTED);
  int r = tx_statement_start(db, &tx) < 0 || heap_scan(db, &tx, range, rows) < 0;
  tx_end(db, &tx);
  return r ? -1 : 0;
}

// 0 found, 1 absent, -1 error.
int
kv_get(struct database *db, int key, int64 *value, uint64 *txid)
{
  struct key_range range = { KV_TABLE, 0, order_key(key), order_key(key) };
  struct rowset rows;
  if(kv_read(db, &range, &rows) < 0)
    return -1;
  if(rows.count == 0)
    return 1;
  *value = kv_value(rows.rows[0]);
  if(txid)
    *txid = rows.rows[0]->xmin;
  return 0;
}

// Apply all operations as one transaction.  A put replaces an existing row.
int
kv_commit(struct database *db, struct ipc_op *ops, uint nops, int wal_only)
{
  static struct transaction tx;
  struct db_row *row;
  int r = 0;
  TRACE(0, "%d changes from the command line", nops);
  tx_begin(db, &tx, ISO_READ_COMMITTED);
  for(uint i = 0; r >= 0 && i < nops; i++){
    r = heap_lock(db, &tx, KV_TABLE, order_key(ops[i].key), &row);
    if(ops[i].type == OP_PUT)
      r = r < 0 ? -1 : heap_change(db, OP_PUT, kv_encode(ops[i].key, ops[i].value));
    else if(r == 1)
      r = heap_change(db, OP_DELETE, row);
  }
  if(r >= 0)
    r = tx_statement_end(db, &tx, 0) < 0 ? -1 : tx_commit(db, &tx, wal_only);
  tx_end(db, &tx);
  return r < 0 ? -1 : 0;
}

int
kv_scan(struct database *db)
{
  struct key_range range = { KV_TABLE, 0, 0, ~0UL };
  struct rowset rows;
  if(kv_read(db, &range, &rows) < 0)
    return -1;
  for(uint i = 0; i < rows.count; i++){
    char line[96];
    format_text(line, sizeof(line), "key=%d value=%l xmin=%l",
                (int)order_key_number(rows.rows[i]->key), kv_value(rows.rows[i]),
                rows.rows[i]->xmin);
    printf("%s\n", line);
  }
  printf("mygres: kv rows=%d\n", rows.count);
  return 0;
}
