#include "user/mygres/libpq/libpq.h"
#include "user/ssh_crypto.h"

// Login with SCRAM-SHA-256 (RFC 5802 and 7677), as in PostgreSQL.
//
// pg_auth has one line per user, "name SCRAM-SHA-256$count:salt$stored:server"
// with binary parts in base64: the form that PostgreSQL keeps in pg_authid.  It
// cannot be used to log in, and the password never crosses the network.  If the file
// is empty everybody may connect; if it cannot be read, nobody.

#define ITERATIONS 4096
#define SALT_LEN   16
#define NONCE_LEN  18
#define MAX_FILE   8192
#define MAX_USER   64

struct verifier {
  uchar salt[SALT_LEN];
  uchar stored_key[32];
  uchar server_key[32];
};

static char file_text[MAX_FILE + 1];

static int
base64_encode(uchar *in, uint n, char *out)
{
  static char digits[] =
    "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/";
  uint k = 0;
  for(uint i = 0; i < n; i += 3){
    uint v = in[i] << 16 | (i + 1 < n ? in[i + 1] << 8 : 0) |
             (i + 2 < n ? in[i + 2] : 0);
    out[k++] = digits[v >> 18];
    out[k++] = digits[v >> 12 & 63];
    out[k++] = i + 1 < n ? digits[v >> 6 & 63] : '=';
    out[k++] = i + 2 < n ? digits[v & 63] : '=';
  }
  out[k] = 0;
  return k;
}

// Exactly n bytes, or -1.
static int
base64_decode(char *in, uint length, uchar *out, uint n)
{
  uint got = 0, bits = 0, v = 0;
  if(length != (n + 2) / 3 * 4)
    return -1;
  for(uint i = 0; i < length && in[i] != '='; i++){
    char c = in[i];
    int d = c >= 'A' && c <= 'Z' ? c - 'A' : c >= 'a' && c <= 'z' ? c - 'a' + 26 :
            c >= '0' && c <= '9' ? c - '0' + 52 : c == '+' ? 62 :
            c == '/' ? 63 : -1;
    if(d < 0)
      return -1;
    v = v << 6 | d;
    bits += 6;
    if(bits >= 8){
      bits -= 8;
      if(got == n)
        return -1;
      out[got++] = v >> bits;
    }
  }
  return got == n ? 0 : -1;
}

static int
hmac(uchar out[32], uchar *key, char *text)
{
  return ssh_hmac_sha256(out, key, 32, (uchar *)text, strlen(text));
}

static int
make_verifier(char *password, struct verifier *v)
{
  uchar block[SALT_LEN + 4], u[32], salted[32], client_key[32];
  if(getrandom(v->salt, SALT_LEN) != SALT_LEN)
    return -1;
  // PBKDF2 with one block of output.
  memmove(block, v->salt, SALT_LEN);
  block[SALT_LEN] = block[SALT_LEN + 1] = block[SALT_LEN + 2] = 0;
  block[SALT_LEN + 3] = 1;
  int n = strlen(password);
  if(ssh_hmac_sha256(u, (uchar *)password, n, block, sizeof(block)) < 0)
    return -1;
  memmove(salted, u, 32);
  for(uint i = 1; i < ITERATIONS; i++){
    if(ssh_hmac_sha256(u, (uchar *)password, n, u, 32) < 0)
      return -1;
    for(uint j = 0; j < 32; j++)
      salted[j] ^= u[j];
  }
  if(hmac(client_key, salted, "Client Key") < 0 ||
     hmac(v->server_key, salted, "Server Key") < 0)
    return -1;
  ssh_sha256(v->stored_key, client_key, 32);
  return 0;
}

// Length of pg_auth, or -1 if it cannot be read.
static int
load_file(void)
{
  struct stat st;
  file_text[0] = 0;
  int fd = open(AUTH_PATH, O_RDONLY);
  if(fd < 0)
    return -1;
  int n = fstat(fd, &st) < 0 || st.size > MAX_FILE ? -1 : (int)st.size;
  if(n > 0 && pread(fd, file_text, n, 0) != n)
    n = -1;
  close(fd);
  file_text[n > 0 ? n : 0] = 0;
  return n;
}

// The user's line, or 0.
static char *
find_user(char *user)
{
  uint n = strlen(user);
  for(char *p = file_text; *p; ){
    if(memcmp(p, user, n) == 0 && p[n] == ' ')
      return p;
    while(*p && *p++ != '\n')
      ;
  }
  return 0;
}

static int
parse_verifier(char *line, struct verifier *v)
{
  char prefix[] = " SCRAM-SHA-256$4096:";
  char *p = strchr(line, ' ');
  uint n = strlen(prefix);
  if(p == 0 || strncmp(p, prefix, n) != 0)
    return -1;
  p += n;
  // salt (24 characters) $ stored key (44) : server key (44)
  for(uint i = 0; i < 24 + 1 + 44 + 1 + 44; i++)
    if(p[i] == 0)
      return -1;
  return p[24] == '$' && p[69] == ':' &&
         base64_decode(p, 24, v->salt, SALT_LEN) == 0 &&
         base64_decode(p + 25, 44, v->stored_key, 32) == 0 &&
         base64_decode(p + 70, 44, v->server_key, 32) == 0 ? 0 : -1;
}

// Replace a user's line, or remove it if line is 0.
static int
write_user(char *user, char *line)
{
  char *path = AUTH_PATH ".new";
  int n = load_file();
  if(n < 0){
    printf("mygres: cannot read %s; the server creates it when it starts\n",
           AUTH_PATH);
    return -1;
  }
  char *old = find_user(user);
  if(old == 0 && line == 0){
    printf("mygres: no user %s\n", user);
    return -1;
  }
  if(old){
    char *end = old;
    while(*end && *end++ != '\n')
      ;
    memmove(old, end, strlen(end) + 1);
  }
  n = strlen(file_text);
  uint add = line ? strlen(line) : 0;
  if(n + add > MAX_FILE){
    printf("mygres: too many users\n");
    return -1;
  }
  int fd = open(path, O_CREATE | O_RDWR | O_TRUNC, 0600);
  int ok = fd >= 0 && (n == 0 || pwrite(fd, file_text, n, 0) == n) &&
           (add == 0 || pwrite(fd, line, add, n) == (int)add) && fsync(fd) == 0;
  if(fd >= 0)
    close(fd);
  if(!ok || rename(path, AUTH_PATH) < 0){
    printf("mygres: cannot write %s\n", AUTH_PATH);
    return -1;
  }
  return 0;
}

int
auth_set_password(char *user, char *password)
{
  struct verifier v;
  char line[256], salt[28], stored[48], server[48];
  uint n = strlen(user);
  for(uint i = 0; i < n; i++)
    if((uchar)user[i] <= ' ' || user[i] == ',' || user[i] == '=')
      n = 0;
  if(n == 0 || n >= MAX_USER || password[0] == 0){
    printf("mygres: a user name (without blanks) and a password are needed\n");
    return -1;
  }
  if(make_verifier(password, &v) < 0)
    return -1;
  base64_encode(v.salt, SALT_LEN, salt);
  base64_encode(v.stored_key, 32, stored);
  base64_encode(v.server_key, 32, server);
  format_text(line, sizeof(line), "%s SCRAM-SHA-256$%d:%s$%s:%s\n", user,
              ITERATIONS, salt, stored, server);
  return write_user(user, line);
}

int
auth_drop_user(char *user)
{
  return write_user(user, 0);
}

static void
send_authentication(uint32 code, char *text, int list)
{
  pq_begin('R');
  pq_put32(code);
  if(text)
    pq_put_bytes(text, strlen(text) + list);
  if(list)
    pq_put_bytes("", 1);          // ends the list of mechanisms
  pq_end();
}

// Copy the value of "x=..." up to the next comma.
static int
attribute(char **p, char name, char *out, uint size)
{
  uint n = 0;
  if((*p)[0] != name || (*p)[1] != '=')
    return -1;
  for(*p += 2; **p && **p != ','; (*p)++){
    if(n + 1 >= size)
      return -1;
    out[n++] = **p;
  }
  out[n] = 0;
  if(**p == ',')
    (*p)++;
  return n;
}

static int
exchange(struct database *db, char *user)
{
  struct verifier v;
  static char client_first[256], server_first[256], final[512], message[1024];
  char client_nonce[128], nonce[160], salt[28], text[160];
  uchar random[NONCE_LEN], signature[32], key[32], proof[32];
  uchar *body;
  uint length;
  char type;

  char *line = find_user(user);
  int known = line && parse_verifier(line, &v) == 0;
  if(!known){
    // Do not tell that the user does not exist: go on with a made-up salt that
    // stays the same for this name.
    if(hmac(key, db->shm->login_secret, user) < 0)
      return -1;
    memset(&v, 0, sizeof(v));
    memmove(v.salt, key, SALT_LEN);
  }

  send_authentication(10, "SCRAM-SHA-256", 1);
  if(pq_flush() < 0 || pq_message(&type, &body, &length) < 0 || type != 'p')
    return -1;
  uchar *p = body, *end = body + length;
  char *mechanism = pq_get_string(&p, end);
  if(mechanism == 0 || strcmp(mechanism, "SCRAM-SHA-256") != 0 || p + 4 > end)
    return -1;
  p += 4;
  // n,,n=user,r=nonce.  "y" says that the client could bind to a TLS channel.
  char *first = (char *)p;
  if((first[0] != 'n' && first[0] != 'y') || first[1] != ',' || first[2] != ',' ||
     strlen(first) >= sizeof(client_first) + 3)
    return -1;
  char *binding = first[0] == 'n' ? "biws" : "eSws";
  strcpy(client_first, first + 3);
  char *q = client_first;
  if(attribute(&q, 'n', text, sizeof(text)) < 0 ||
     attribute(&q, 'r', client_nonce, sizeof(client_nonce)) < 1 ||
     getrandom(random, NONCE_LEN) != NONCE_LEN)
    return -1;

  strcpy(nonce, client_nonce);
  base64_encode(random, NONCE_LEN, nonce + strlen(nonce));
  base64_encode(v.salt, SALT_LEN, salt);
  format_text(server_first, sizeof(server_first), "r=%s,s=%s,i=%d", nonce, salt,
              ITERATIONS);
  send_authentication(11, server_first, 0);
  if(pq_flush() < 0 || pq_message(&type, &body, &length) < 0 || type != 'p' ||
     length >= sizeof(final))
    return -1;

  // c=binding,r=nonce,p=proof
  memmove(final, body, length + 1);
  q = final;
  if(attribute(&q, 'c', text, sizeof(text)) < 0 || strcmp(text, binding) != 0 ||
     attribute(&q, 'r', text, sizeof(text)) < 0 || strcmp(text, nonce) != 0)
    return -1;
  uint without_proof = q - final - 1;
  int n = attribute(&q, 'p', text, sizeof(text));
  if(n < 0 || base64_decode(text, n, proof, 32) < 0)
    return -1;
  final[without_proof] = 0;
  format_text(message, sizeof(message), "%s,%s,%s", client_first, server_first,
              final);

  // The proof is the client key xor this signature, and the stored key is the
  // hash of the client key.
  if(hmac(signature, v.stored_key, message) < 0)
    return -1;
  for(uint i = 0; i < 32; i++)
    proof[i] ^= signature[i];
  ssh_sha256(key, proof, 32);
  uint different = !known;
  for(uint i = 0; i < 32; i++)
    different |= key[i] ^ v.stored_key[i];
  if(different)
    return -1;

  // Prove to the client that the server knows the password as well.
  if(hmac(signature, v.server_key, message) < 0)
    return -1;
  strcpy(text, "v=");
  base64_encode(signature, 32, text + 2);
  send_authentication(12, text, 0);
  return 0;
}

// Returns 0 if the user may connect.
int
authenticate(struct database *db, char *user)
{
  int n = load_file();
  if(n < 0 || (n > 0 && exchange(db, user) < 0)){
    // The same answer whatever went wrong.
    fail("28P01", "password authentication failed for user \"%s\"", user);
    pq_error("FATAL", &last_error);
    pq_flush();
    return -1;
  }
  send_authentication(0, 0, 0);
  return 0;
}
