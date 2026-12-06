// Minimal DRM device core.  It provides the common /dev/dri/card0 character
// file and delegates policy/hardware operations to one DRM driver.
//
// Ported from rpi3-VideoCore kernel/drivers/gpu/drm/drm_drv.c.  Differences
// on the ARM32 ports: no poll hook in struct file_operations, and no sysfs
// class device (struct device here is a platform-bus device only), so the
// card is just a character device; init creates /dev/dri/card0.
#include "kernel/types.h"
#include "kernel/param.h"
#include "kernel/aarch64.h"
#include "kernel/spinlock.h"
#include "kernel/sleeplock.h"
#include "kernel/fs.h"
#include "kernel/file.h"
#include "kernel/defs.h"
#include "kernel/device.h"
#include "kernel/drm_drv.h"

static struct drm_device *card0;

static int
drm_open_file(struct file *f)
{
  if(card0 == 0 || card0->driver == 0)
    return -1;
  f->private_data = 0;
  return card0->driver->open ? card0->driver->open(card0, f) : 0;
}

static void
drm_release_file(struct file *f)
{
  if(card0 && card0->driver && card0->driver->postclose)
    card0->driver->postclose(card0, f);
  f->private_data = 0;
}

static int
drm_ioctl_file(struct file *f, uint64 cmd, uint64 arg)
{
  if(card0 == 0 || card0->driver == 0 || card0->driver->ioctl == 0)
    return -1;
  return card0->driver->ioctl(card0, f, cmd, arg);
}

static int
drm_mmap_file(struct file *f, struct vm_area_struct *vma)
{
  if(card0 == 0 || card0->driver == 0 || card0->driver->mmap == 0)
    return -1;
  return card0->driver->mmap(card0, f, vma);
}

int
drm_dev_register(struct drm_device *dev)
{
  static struct file_operations drm_fops = {
    .open = drm_open_file,
    .release = drm_release_file,
    .ioctl = drm_ioctl_file,
    .mmap = drm_mmap_file,
  };

  if(dev == 0 || card0 || dev->driver == 0 || dev->name == 0 ||
     dev->devnode == 0 || dev->major < 0 || dev->minor < 0)
    return -1;
  if(register_chrdev(dev->major, dev->devnode, &drm_fops) < 0)
    return -1;
  card0 = dev;
  dev->registered = 1;
  return 0;
}

int
drm_dev_unregister(struct drm_device *dev)
{
  if(dev == 0 || dev != card0 || !dev->registered)
    return -1;
  // register_chrdev() has no counterpart; the major stays claimed and
  // opens fail while card0 is unset.
  card0 = 0;
  dev->registered = 0;
  return 0;
}
