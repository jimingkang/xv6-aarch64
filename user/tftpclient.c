#include <uapi/types.h>
#include <fcntl.h>
#include "user/user.h"

#define TFTP_PORT 69
#define LOCAL_PORT 49152
#define TFTP_BLOCK_SIZE 512
#define TFTP_PACKET_SIZE (TFTP_BLOCK_SIZE + 4)
#define TFTP_RETRIES 5
#define TFTP_TIMEOUT_TICKS 10
#define TFTP_PROGRESS_BYTES (16 * 1024)
#define TFTP_PATH_SIZE 128
#define TFTP_DEFAULT_SERVER "192.168.0.195"
#define TFTP_DEFAULT_FILE "kernel8-xv6_wifi.img"

// Keep transfer buffers out of the small user call stack.  The client binds a
// fixed UDP port, so only one active instance is supported anyway and
// process-private BSS storage is sufficient.
static char tftp_final_path[TFTP_PATH_SIZE];
static uchar tftp_rrq[256];
static uchar tftp_packet[TFTP_PACKET_SIZE];

static int
parse_ipv4(const char *text, uint32 *address)
{
  uint32 result = 0;
  int octets = 0;
  const char *p = text;

  while(*p){
    int value = 0, digits = 0;
    while(*p >= '0' && *p <= '9'){
      value = value * 10 + *p++ - '0';
      if(value > 255)
        return -1;
      digits++;
    }
    if(digits == 0)
      return -1;
    result = (result << 8) | value;
    octets++;
    if(octets < 4){
      if(*p++ != '.')
        return -1;
    } else if(*p != 0){
      return -1;
    }
  }
  if(octets != 4)
    return -1;
  *address = result;
  return 0;
}

static void
put16(uchar *p, uint16 value)
{
  p[0] = value >> 8;
  p[1] = value;
}

static uint16
get16(const uchar *p)
{
  return ((uint16)p[0] << 8) | p[1];
}

static int
send_ack(uint32 server, uint16 server_port, uint16 block)
{
  uchar packet[4];
  put16(packet, 4);
  put16(packet + 2, block);
  return udp_send(server, LOCAL_PORT, server_port, packet, sizeof(packet)) == 4
           ? 0 : -1;
}

static void
print_progress(int total, int start_ticks)
{
  int elapsed = uptime() - start_ticks;
  int rate_tenths = elapsed > 0 ? (total / 1024 * 100) / elapsed : 0;
    printf("\rtftpclient: %d bytes, %d.%d KB/s", total,
         rate_tenths / 10, rate_tenths % 10);
}

static int
wait_packet(uint32 server, uint16 *server_port, int port,
            uchar *packet, int capacity)
{
  for(;;){
    uint32 source;
    uint16 source_port;
    int n = udp_recv_timeout(port, &source, &source_port, packet, capacity,
                             TFTP_TIMEOUT_TICKS);
    if(n < 0)
      return -1;
    if(n == 0)
      return 0;
    if(n > 0){
      if(source != server)
        continue;
      if(*server_port != 0 && source_port != *server_port)
        continue;
      if(*server_port == 0)
        *server_port = source_port;
      return n;
    }
  }
}

static int
make_rrq(uchar *packet, int capacity, const char *filename)
{
  const char mode[] = "octet";
  int name_len = strlen(filename);
  int mode_len = sizeof(mode);
  int length = 2 + name_len + 1 + mode_len;
  if(name_len == 0 || length > capacity)
    return -1;
  put16(packet, 1);
  memmove(packet + 2, filename, name_len);
  packet[2 + name_len] = 0;
  memmove(packet + 3 + name_len, mode, mode_len);
  return length;
}

static int
receive_first_data(uint32 server, int port, const uchar *rrq, int rrq_len,
                   uchar *packet, int *packet_len, uint16 *server_port)
{
  for(int retry = 0; retry < TFTP_RETRIES; retry++){
    if(udp_send(server, LOCAL_PORT, TFTP_PORT, rrq, rrq_len) != rrq_len)
      return -1;
    int n = wait_packet(server, server_port, port, packet, TFTP_PACKET_SIZE);
    if(n < 0)
      return -1;
    if(n > 0){
      *packet_len = n;
      return 0;
    }
    printf("tftpclient: timeout waiting for server response (%d/%d)\n",
           retry + 1, TFTP_RETRIES);
  }
  return -1;
}

static int
download(uint32 server, const char *remote_name, const char *local_name)
{
  char *final_path = tftp_final_path;
  uchar *rrq = tftp_rrq;
  uchar *packet = tftp_packet;
  uint16 server_port = 0, expected_block = 1, last_ack = 0;
  int rrq_len, packet_len, fd = -1, total = 0, retries = 0, name_len;
  int start_ticks, last_progress = 0;

  memset(final_path, 0, TFTP_PATH_SIZE);
  memmove(final_path, "/boot/", sizeof("/boot/"));
  rrq_len = make_rrq(rrq, 256, remote_name);
  name_len = strlen(local_name);
  if(rrq_len < 0 || name_len == 0 ||
     name_len + sizeof("/boot/") > TFTP_PATH_SIZE ||
     strchr(remote_name, '/') != 0 || strchr(local_name, '/') != 0){
    printf("tftpclient: invalid remote/local basename or filename is too long\n");
    return -1;
  }
  memmove(final_path + sizeof("/boot/") - 1, local_name, name_len + 1);
  if(udp_bind(LOCAL_PORT) < 0){
    printf("tftpclient: cannot bind local UDP port %d\n", LOCAL_PORT);
    return -1;
  }

  start_ticks = uptime();
  printf("tftpclient: requesting %s from %d.%d.%d.%d\n", remote_name,
         (server >> 24) & 255, (server >> 16) & 255,
         (server >> 8) & 255, server & 255);
  if(receive_first_data(server, LOCAL_PORT, rrq, rrq_len, packet,
                        &packet_len, &server_port) < 0){
    printf("tftpclient: no response from server\n");
    goto failed;
  }

  // Do not destroy a known-good boot image merely because Wi-Fi is being
  // rekeyed or the TFTP server is temporarily unreachable.  Truncate the
  // destination only after the server has answered the RRQ.
  fd = open(final_path, O_WRONLY | O_CREATE | O_TRUNC);
  if(fd < 0){
    printf("tftpclient: cannot create %s (check that /boot is mounted rw)\n",
           final_path);
    goto failed;
  }

  for(;;){
    uint16 opcode;
    if(packet_len < 2){
      printf("tftpclient: malformed packet\n");
      goto failed;
    }
    opcode = get16(packet);
    if(opcode == 5){
      char message[128];
      int code = packet_len >= 4 ? get16(packet + 2) : -1;
      int length = 0;
      if(packet_len < 4){
        memmove(message, "malformed error", sizeof("malformed error"));
      } else {
        while(length < packet_len - 4 && length < sizeof(message) - 1 &&
              packet[length + 4] != 0){
          message[length] = packet[length + 4];
          length++;
        }
        message[length] = 0;
      }
      printf("tftpclient: server error %d: %s\n", code, message);
      goto failed;
    }
    if(opcode != 3 || packet_len < 4 ||
       packet_len > TFTP_PACKET_SIZE){
      printf("tftpclient: unexpected opcode or packet size\n");
      goto failed;
    }

    uint16 block = get16(packet + 2);
    if(block == expected_block){
      int data_len = packet_len - 4;
      if(data_len > 0 && write(fd, packet + 4, data_len) != data_len){
        printf("tftpclient: failed writing downloaded data\n");
        goto failed;
      }
      total += data_len;
      if(total - last_progress >= TFTP_PROGRESS_BYTES){
        print_progress(total, start_ticks);
        last_progress = total;
      }
      if(send_ack(server, server_port, block) < 0){
        printf("tftpclient: failed sending ACK for block %d\n", block);
        goto failed;
      }
      last_ack = block;
      expected_block++;
      retries = 0;
      if(data_len < TFTP_BLOCK_SIZE)
        break;
    } else if(block == last_ack){
      if(send_ack(server, server_port, last_ack) < 0)
        goto failed;
    }

    for(;;){
      packet_len = wait_packet(server, &server_port, LOCAL_PORT,
                               packet, TFTP_PACKET_SIZE);
      if(packet_len < 0){
        printf("tftpclient: UDP receive failed\n");
        goto failed;
      }
      if(packet_len > 0)
        break;
      if(++retries > TFTP_RETRIES){
        printf("tftpclient: transfer timed out\n");
        goto failed;
      }
      printf("tftpclient: retrying block %d (%d/%d)\n",
             last_ack, retries, TFTP_RETRIES);
      if(send_ack(server, server_port, last_ack) < 0)
        goto failed;
    }
  }

  if(close(fd) < 0){
    printf("tftpclient: close failed\n");
    udp_unbind(LOCAL_PORT);
    return -1;
  }
  if(udp_unbind(LOCAL_PORT) < 0){
    printf("tftpclient: failed to release UDP port\n");
    return -1;
  }
  if(total != last_progress)
    print_progress(total, start_ticks);
  int elapsed = uptime() - start_ticks;
  int rate_tenths = elapsed > 0 ? (total / 1024 * 100) / elapsed : 0;
  printf("\ntftpclient: downloaded %s (%d bytes in %d.%d s, avg %d.%d KB/s) to %s\n",
         remote_name, total, elapsed / 10, elapsed % 10,
         rate_tenths / 10, rate_tenths % 10, final_path);
  return 0;

failed:
  if(fd >= 0)
    close(fd);
  udp_unbind(LOCAL_PORT);
  if(fd >= 0)
    printf("tftpclient: incomplete download remains at %s\n", final_path);
  else
    printf("tftpclient: existing %s was left unchanged\n", final_path);
  return -1;
}

int
main(int argc, char **argv)
{
  uint32 server;
  const char *server_name = TFTP_DEFAULT_SERVER;
  const char *remote_name = TFTP_DEFAULT_FILE;
  const char *local_name;

  // tftpclient [server-ip [remote-filename [local-filename]]]
  // The file is written to /boot/<local-filename> (default: the remote
  // name), e.g. "tftpclient 192.168.0.195 bootcode.bin" installs a new VPU
  // stage-1 and "tftpclient 192.168.0.195 bootcode.bin.orig bootcode.bin"
  // puts the firmware's one back.
  if(argc > 4){
    printf("usage: tftpclient [server-ip [remote-filename [local-filename]]]\n");
    exit(1);
  }
  if(argc >= 2)
    server_name = argv[1];
  if(argc >= 3)
    remote_name = argv[2];
  local_name = argc == 4 ? argv[3] : remote_name;
  if(parse_ipv4(server_name, &server) < 0){
    printf("tftpclient: invalid server IPv4 address: %s\n", server_name);
    printf("usage: tftpclient [server-ip [remote-filename [local-filename]]]\n");
    exit(1);
  }
  exit(download(server, remote_name, local_name) < 0 ? 1 : 0);
}
