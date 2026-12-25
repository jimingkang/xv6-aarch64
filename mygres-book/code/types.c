static struct type {
  uint32 oid;
  char *name;
  short width;                    // -1: of variable length
  char category;                  // as in PostgreSQL's pg_type
  char key;                       // sorts like its number: can be db_row.key
} types[] = {
  { TYPE_BOOL, "boolean", 1, 'B', 1 },
  { TYPE_INT2, "smallint", 2, 'N', 1 },
  { TYPE_INT4, "integer", 4, 'N', 1 },
  { TYPE_INT8, "bigint", 8, 'N', 1 },
  { TYPE_NUMERIC, "numeric", -1, 'N', 0 },
  { TYPE_FLOAT4, "real", 4, 'N', 0 },
  { TYPE_FLOAT8, "double precision", 8, 'N', 0 },
  { TYPE_TEXT, "text", -1, 'S', 0 },
  { TYPE_VARCHAR, "character varying", -1, 'S', 0 },
  { TYPE_BPCHAR, "character", -1, 'S', 0 },
  { TYPE_BYTEA, "bytea", -1, 'U', 0 },
  { TYPE_DATE, "date", 4, 'D', 1 },
  { TYPE_TIME, "time without time zone", 8, 'D', 1 },
  { TYPE_TIMESTAMP, "timestamp without time zone", 8, 'D', 1 },
  { TYPE_TIMESTAMPTZ, "timestamp with time zone", 8, 'D', 1 },
  { TYPE_UUID, "uuid", 16, 'U', 0 },
  { TYPE_UNKNOWN, "unknown", -1, 'X', 0 },
};
