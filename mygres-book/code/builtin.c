static struct table_def builtin[] = {
  { 1, KV_TABLE, "kv", 2, 0, 0, 0, 0, {
    { "key", TYPE_INT4, 1, -1 }, { "value", TYPE_INT8, 0, -1 } } },
  { 1, PG_CLASS, "pg_class", 2, -1, -1, 0, 0, {
    { "oid", TYPE_INT8, 1, -1 }, { "relname", TYPE_TEXT, 1, -1 } } },
  { 1, PG_ATTRIBUTE, "pg_attribute", 7, -1, -1, 0, 0, {
    { "attrelid", TYPE_INT8, 1, -1 }, { "attname", TYPE_TEXT, 1, -1 },
    { "atttypid", TYPE_INT8, 1, -1 }, { "attnum", TYPE_INT4, 1, -1 },
    { "attnotnull", TYPE_BOOL, 1, -1 }, { "indisprimary", TYPE_BOOL, 1, -1 },
    { "atttypmod", TYPE_INT4, 0, -1 } } },
  { 1, PG_INDEX, "pg_index", 5, -1, -1, 0, 0, {
    { "indrelid", TYPE_INT8, 1, -1 }, { "indkey", TYPE_INT4, 1, -1 },
    { "indexname", TYPE_TEXT, 1, -1 }, { "indisunique", TYPE_BOOL, 1, -1 },
    { "indisprimary", TYPE_BOOL, 1, -1 } } },
};
