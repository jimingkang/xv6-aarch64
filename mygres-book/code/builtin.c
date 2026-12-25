static struct table_def builtin[] = {
  { 1, KV_TABLE, "kv", 2, 0, 0, 0, {
    { "key", TYPE_INT4, 1 }, { "value", TYPE_INT8, 0 } } },
  { 1, PG_CLASS, "pg_class", 2, -1, 0, 0, {
    { "oid", TYPE_INT8, 1 }, { "relname", TYPE_TEXT, 1 } } },
  { 1, PG_ATTRIBUTE, "pg_attribute", 6, -1, 0, 0, {
    { "attrelid", TYPE_INT8, 1 }, { "attname", TYPE_TEXT, 1 },
    { "atttypid", TYPE_INT8, 1 }, { "attnum", TYPE_INT4, 1 },
    { "attnotnull", TYPE_BOOL, 1 }, { "indisprimary", TYPE_BOOL, 1 } } },
};
