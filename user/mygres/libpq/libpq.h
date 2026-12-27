#ifndef MYGRES_LIBPQ_H
#define MYGRES_LIBPQ_H

#include "user/mygres/mygres.h"

// Messages of the PostgreSQL v3 protocol.  Output is collected and sent by
// pq_flush(); a broken connection shows up there and in pq_message().

#define PQ_MAX_MESSAGE (256U * 1024U)

void pq_init(int fd);
void pq_watch(int (*alive)(void));
int socket_wait(int fd, int ms);
int pq_startup_packet(uchar **body, uint *length);
int pq_message(char *type, uchar **body, uint *length);
int pq_write_byte(char c);
int pq_flush(void);
void pq_hold(void);
int pq_drop(void);

void pq_begin(char type);
void pq_put16(uint value);
void pq_put32(uint32 value);
void pq_put64(uint64 value);
void pq_put_bytes(void *data, uint n);
void pq_put_string(char *s);
void pq_end(void);
void pq_put_message(char type, void *body, uint n);
void pq_error(char *severity, struct error *e);

uint pq_get16(uchar *p);
uint32 pq_get32(uchar *p);
char *pq_get_string(uchar **p, uchar *end);

// tcop/gateway.c: the connection of a standby's backend to the primary.
int gw_open(struct database *db);
void gw_close(void);
uint gw_connection(void);
void gw_put(char type, void *body, uint n);
int gw_send(void);
int gw_get(char *type, uchar **body, uint *length);
void gw_error(uchar *body, uint n, struct error *e);

#endif
