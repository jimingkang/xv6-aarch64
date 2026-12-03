// Minimal Linux-style input core and evdev bridge.
//
// Device drivers report state changes through input_report_key()/input_sync().
// The input core keeps the current key state and fans events out to every
// open file of /dev/input/eventN (character major INPUT, minor N).  Like Linux
// evdev,
// each open file gets its own buffer, so readers do not steal events from one
// another and never see events from before they opened the device.

#include <kernel/types.h>
#include <kernel/param.h>
#include "aarch64.h"
#include <kernel/spinlock.h>
#include <kernel/sleeplock.h>
#include <kernel/fs.h>
#include <kernel/proc.h>
#include <kernel/file.h>
#include <kernel/fcntl.h>
#include <kernel/defs.h>
#include <kernel/device.h>
#include <kernel/input.h>
#include <kernel/win32k.h>
#include <kernel/module.h>
#include <kernel/slab.h>
#include <uapi/poll.h>

// Slab objects must fit within one backing page.
_Static_assert(sizeof(struct input_dev) <= PGSIZE, "input_dev too large");
_Static_assert(sizeof(struct evdev_client) <= PGSIZE, "evdev_client too large");
_Static_assert((EVDEV_BUFFER & (EVDEV_BUFFER - 1)) == 0,
               "EVDEV_BUFFER must be a power of two");

// Lock order: input_devices_lock, then input_dev.lock.
static struct spinlock input_devices_lock;
static struct input_dev *devices[INPUT_MAX_DEVICES];
static struct kmem_cache input_dev_cache;
static struct kmem_cache evdev_client_cache;

static void
input_put_device(struct input_dev *dev)
{
  int last;

  acquire(&dev->lock);
  if(dev->refs <= 0)
    panic("input_put_device");
  last = --dev->refs == 0;
  release(&dev->lock);
  if(last)
    kmem_cache_free(&input_dev_cache, dev);
}

// Caller holds dev->lock.
static void
evdev_push(struct evdev_client *client, uint16 type, uint16 code, int value)
{
  struct input_event *ev = &client->buffer[client->head++ % EVDEV_BUFFER];
  ev->type = type;
  ev->code = code;
  ev->value = value;
}

// Caller holds dev->lock.
static void
evdev_pass_event(struct evdev_client *client, uint16 type, uint16 code,
                 int value)
{
  if(client->head - client->tail >= EVDEV_BUFFER - 1){
    // This reader fell behind.  Like Linux, discard its backlog and tell it
    // with SYN_DROPPED; it must ignore events up to the next SYN_REPORT.
    // SYN_DROPPED becomes readable together with that next complete frame.
    client->tail = client->head;
    client->packet_head = client->tail;
    evdev_push(client, EV_SYN, SYN_DROPPED, 0);
  }
  evdev_push(client, type, code, value);
  // One HID report is one frame.  Publish and wake the reader only when the
  // frame is complete, so read() never returns half a frame (Linux evdev).
  if(type == EV_SYN && code == SYN_REPORT){
    client->packet_head = client->head;
    wakeup(client);
    epollnotify_file(client->file);
  }
}

// Caller holds dev->lock.
static void
input_queue_locked(struct input_dev *dev, uint16 type, uint16 code, int value)
{
  // Linux evdev_grab(): while one open file holds EVIOCGRAB, the device's
  // events go to that file only (and other handlers, such as the keyboard's
  // console path, check input_grabbed()).
  if(dev->grab)
    evdev_pass_event(dev->grab, type, code, value);
  else
    for(struct evdev_client *c = dev->clients; c; c = c->next)
      evdev_pass_event(c, type, code, value);
  dev->sync_pending = !(type == EV_SYN && code == SYN_REPORT);
  // The kernel window manager is one more consumer, like a Linux
  // input_handler next to evdev.
  win32k_input_event(type, code, value);
}

static int
evdev_open(struct file *f)
{
  struct evdev_client *client;
  struct input_dev *dev;

  client = kmem_cache_alloc(&evdev_client_cache);
  if(client == 0)
    return -1;
  memset(client, 0, sizeof(*client));   // recycled slab object: reset head/tail

  acquire(&input_devices_lock);
  int minor = f->ip ? f->ip->minor : -1;
  dev = minor >= 0 && minor < INPUT_MAX_DEVICES ? devices[minor] : 0;
  if(dev == 0){
    release(&input_devices_lock);
    kmem_cache_free(&evdev_client_cache, client);
    return -1;              // no keyboard attached (Linux: -ENODEV)
  }
  acquire(&dev->lock);
  dev->refs++;
  client->dev = dev;
  client->file = f;
  client->next = dev->clients;
  dev->clients = client;
  release(&dev->lock);
  release(&input_devices_lock);

  f->private_data = client;
  return 0;
}

static void
evdev_release(struct file *f)
{
  struct evdev_client *client = f->private_data;
  struct input_dev *dev;

  if(client == 0)
    return;
  dev = client->dev;
  acquire(&dev->lock);
  if(dev->grab == client)
    dev->grab = 0;
  for(struct evdev_client **pp = &dev->clients; *pp; pp = &(*pp)->next)
    if(*pp == client){
      *pp = client->next;
      break;
    }
  release(&dev->lock);
  kmem_cache_free(&evdev_client_cache, client);
  input_put_device(dev);
}

static int
evdev_read(struct file *f, int user_dst, uint64 dst, int n)
{
  struct evdev_client *client = f->private_data;
  struct input_dev *dev;
  struct input_event ev;
  int copied = 0;

  if(client == 0 || n < (int)sizeof(ev))
    return -1;
  dev = client->dev;
  acquire(&dev->lock);
  while(client->packet_head == client->tail){
    // Buffered events are delivered even after unplug; then report the loss.
    if(dev->disconnected || (f->flags & O_NONBLOCK) || myproc()->killed){
      release(&dev->lock);
      return -1;
    }
    sleep(client, &dev->lock);
  }
  while(n - copied >= (int)sizeof(ev) && client->packet_head != client->tail){
    ev = client->buffer[client->tail++ % EVDEV_BUFFER];
    release(&dev->lock);
    if(either_copyout(user_dst, dst + copied, &ev, sizeof(ev)) < 0)
      return copied ? copied : -1;
    copied += sizeof(ev);
    acquire(&dev->lock);
  }
  release(&dev->lock);
  return copied;
}

static int
evdev_poll(struct file *f, int events)
{
  struct evdev_client *client = f->private_data;
  int ready = 0;
  if(client == 0)
    return POLLERR;
  struct input_dev *dev = client->dev;
  acquire(&dev->lock);
  if((events & POLLIN) && client->packet_head != client->tail)
    ready |= POLLIN;
  if(dev->disconnected)
    ready |= POLLERR;
  release(&dev->lock);
  return ready;
}

// EVIOCGRAB (Linux _IOW('E', 0x90, int)): arg != 0 grabs the device for this
// open file, arg == 0 releases it.  A second grabber gets -1 (Linux EBUSY).
static int
evdev_ioctl(struct file *f, uint64 cmd, uint64 arg)
{
  struct evdev_client *client = f->private_data;
  struct input_dev *dev;
  int r = 0;

  if(client == 0 || cmd != EVIOCGRAB)
    return -1;
  dev = client->dev;
  acquire(&dev->lock);
  if(arg){
    if(dev->grab && dev->grab != client)
      r = -1;
    else
      dev->grab = client;
  } else if(dev->grab == client){
    dev->grab = 0;
  } else {
    r = -1;
  }
  release(&dev->lock);
  return r;
}

int
input_grabbed(struct input_dev *dev)
{
  int r;
  if(dev == 0)
    return 0;
  acquire(&dev->lock);
  r = dev->grab != 0;
  release(&dev->lock);
  return r;
}

void
input_init(void)
{
  static struct file_operations evdev_fops = {
    .open = evdev_open,
    .release = evdev_release,
    .fread = evdev_read,
    .poll = evdev_poll,
    .ioctl = evdev_ioctl,
  };

  if(kmem_cache_init(&input_dev_cache, "input_dev_cache",
                     sizeof(struct input_dev), 16) < 0 ||
     kmem_cache_init(&evdev_client_cache, "evdev_client_cache",
                     sizeof(struct evdev_client), 16) < 0)
    panic("input slab caches");
  initlock(&input_devices_lock, "input-devices");
  memset(devices, 0, sizeof(devices));
  if(register_chrdev(INPUT, "input/event0", &evdev_fops) < 0)
    panic("input chrdev");
}

// Level subsys: the evdev bridge and /dev/input/event0 exist before any
// driver gets a chance to register an input device.
subsys_initcall("input", input_init);

struct input_dev *
input_allocate_device(void)
{
  struct input_dev *dev = kmem_cache_alloc(&input_dev_cache);
  if(dev == 0)
    return 0;
  // Slab objects are recycled without being cleared: a stale registered or
  // disconnected flag (or a stale dev.driver) from an earlier input_dev made
  // input_register_device() refuse a mouse whose .ko loads after boot.
  memset(dev, 0, sizeof(*dev));
  initlock(&dev->lock, "input-device");
  dev->refs = 1;            // the driver's reference
  dev->event_number = -1;
  return dev;
}

// Drop the driver's reference.  Open files may keep the memory alive.
void
input_free_device(struct input_dev *dev)
{
  if(dev == 0)
    return;
  if(dev->registered)
    panic("free registered input");
  input_put_device(dev);
}

void
input_set_capability(struct input_dev *dev, int type, int code)
{
  if(dev == 0)
    return;
  if(type == EV_KEY && code > KEY_RESERVED && code <= KEY_MAX)
    dev->keybit[code / 32] |= 1U << (code % 32);
  else if(type == EV_REL && code >= 0 && code <= REL_MAX)
    dev->relbit |= 1U << code;
}

int
input_register_device(struct input_dev *dev)
{
  int slot = -1;

  if(dev == 0 || dev->name == 0)
    return -1;
  acquire(&input_devices_lock);
  if(dev->registered || dev->disconnected){
    release(&input_devices_lock);
    return -1;
  }
  for(int i = 0; i < INPUT_MAX_DEVICES; i++)
    if(devices[i] == 0){
      slot = i;
      break;
    }
  if(slot < 0){
    release(&input_devices_lock);
    printf("input: no slot for %s\n", dev->name);
    return -1;
  }
  devices[slot] = dev;
  dev->registered = 1;
  dev->event_number = slot;
  release(&input_devices_lock);

  safestrcpy(dev->devnode, "input/event0", sizeof(dev->devnode));
  dev->devnode[strlen(dev->devnode) - 1] = '0' + slot;
  dev->dev.name = dev->devnode;
  dev->dev.class = "input";
  dev->dev.devnode = dev->devnode;
  dev->dev.dev_major = INPUT;
  dev->dev.dev_minor = slot;
  dev->dev.driver_data = dev;
  if(device_register(&dev->dev) < 0){
    acquire(&input_devices_lock);
    devices[slot] = 0;
    dev->registered = 0;
    dev->event_number = -1;
    release(&input_devices_lock);
    return -1;
  }
  printf("input: %s registered as event%d\n", dev->name,
         dev->event_number);
  // An attached relative pointer commonly sends an all-zero first HID
  // report.  That no-change frame is correctly filtered from evdev, but the
  // window manager still needs device presence to reveal its cursor.
  if((dev->relbit & ((1U << REL_X) | (1U << REL_Y))) ==
     ((1U << REL_X) | (1U << REL_Y)))
    win32k_pointer_device(1);
  return 0;
}

// Never sleeps: open files keep their own reference, so the driver's remove
// path does not wait for user space to close /dev/input/event0.
void
input_unregister_device(struct input_dev *dev)
{
  int event_number;
  int pointer;
  int was_registered;
  if(dev == 0)
    return;
  was_registered = dev->registered;
  pointer = (dev->relbit & ((1U << REL_X) | (1U << REL_Y))) ==
            ((1U << REL_X) | (1U << REL_Y));
  if(was_registered)
    device_unregister(&dev->dev);
  acquire(&input_devices_lock);
  for(int i = 0; i < INPUT_MAX_DEVICES; i++)
    if(devices[i] == dev)
      devices[i] = 0;
  acquire(&dev->lock);
  event_number = dev->event_number;
  dev->registered = 0;
  dev->disconnected = 1;
  dev->event_number = -1;
  for(struct evdev_client *c = dev->clients; c; c = c->next)
    wakeup(c);
  release(&dev->lock);
  release(&input_devices_lock);
  printf("input: %s event%d disconnected\n", dev->name, event_number);
  if(was_registered && pointer)
    win32k_pointer_device(0);
}

void
input_report_rel(struct input_dev *dev, int code, int value)
{
  if(dev == 0 || code < 0 || code > REL_MAX || value == 0)
    return;
  acquire(&dev->lock);
  if(dev->registered && !dev->disconnected &&
     (dev->relbit & (1U << code)))
    input_queue_locked(dev, EV_REL, code, value);
  release(&dev->lock);
}

void
input_report_key(struct input_dev *dev, int code, int value)
{
  uint32 mask;
  int old;

  if(dev == 0 || code <= KEY_RESERVED || code > KEY_MAX)
    return;
  mask = 1U << (code % 32);
  acquire(&dev->lock);
  if(!dev->registered || dev->disconnected ||
     !(dev->keybit[code / 32] & mask)){
    release(&dev->lock);
    return;
  }
  old = (dev->keystate[code / 32] & mask) != 0;
  value = value != 0;
  if(old == value){
    release(&dev->lock);
    return;
  }
  if(value)
    dev->keystate[code / 32] |= mask;
  else
    dev->keystate[code / 32] &= ~mask;
  input_queue_locked(dev, EV_KEY, code, value);
  release(&dev->lock);
}

void
input_sync(struct input_dev *dev)
{
  if(dev == 0)
    return;
  acquire(&dev->lock);
  // Like Linux, a frame with no state change produces no SYN_REPORT.
  if(dev->registered && !dev->disconnected && dev->sync_pending)
    input_queue_locked(dev, EV_SYN, SYN_REPORT, 0);
  release(&dev->lock);
}
