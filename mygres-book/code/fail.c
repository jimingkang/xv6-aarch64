int
fail(char *code, char *format, ...)
{
  va_list ap;
  strcpy(last_error.code, code);
  va_start(ap, format);
  format_list(last_error.message, sizeof(last_error.message), format, ap);
  va_end(ap);
  return -1;
}
