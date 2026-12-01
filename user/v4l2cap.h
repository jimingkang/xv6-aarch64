// V4L2 streaming capture for /dev/video0, header-only so each program stays
// one .c file (like winapp.h).  The Linux-style sequence:
//
//   VIDIOC_G_FMT       geometry and pixel format, once
//   VIDIOC_REQBUFS     the driver's fixed pool: CAM_BUFFER_COUNT MMAP slots
//   VIDIOC_STREAMON    start the sensor (first user powers it up)
//   loop:
//     VIDIOC_DQBUF     wait for a filled slot; this fd now owns it
//     ... read the RAW10 in place at map + v4l2_buffer.offset ...
//     VIDIOC_QBUF      give the slot back to the Unicam receiver
//
// The mmap of the whole DMA pool (mmap(0, CAM_MMAP_BYTES, PROT_READ,
// MAP_SHARED, fd, 0)) is the caller's.  A file holds at most one slot, so
// v4l2cap_dqbuf() queues the previous one back first; a program that wants
// to keep two frames in flight opens /dev/video0 twice (camserver).
// Closing the file returns a held slot, and the last close stops the sensor,
// so no STREAMOFF is needed (it would stop the stream for every reader).
//
// The result is a struct cam_frame_hdr, the same header a read() returns, so
// camproc_*_raw() work unchanged; hdr.reserved is the slot index.

#ifndef XV6_USER_V4L2CAP_H
#define XV6_USER_V4L2CAP_H

#include <uapi/videodev2.h>

struct v4l2cap {
  int fd;
  const uchar *map;             // the caller's mmap of the DMA pool
  struct v4l2_format fmt;
  uint32 cam_format;            // CAM_FMT_* for camproc
  int held;                     // slot index owned by this file, or -1
};

static uint32
v4l2cap_cam_format(uint32 pixelformat)
{
  switch(pixelformat){
  case V4L2_PIX_FMT_SBGGR10P: return CAM_FMT_SBGGR10P;
  case V4L2_PIX_FMT_SGBRG10P: return CAM_FMT_SGBRG10P;
  case V4L2_PIX_FMT_SGRBG10P: return CAM_FMT_SGRBG10P;
  case V4L2_PIX_FMT_SRGGB10P: return CAM_FMT_SRGGB10P;
  }
  return 0;
}

static int
v4l2cap_start(struct v4l2cap *c, int fd, const uchar *map)
{
  struct v4l2_requestbuffers req;
  uint32 type = V4L2_BUF_TYPE_VIDEO_CAPTURE;

  memset(c, 0, sizeof(*c));
  c->fd = fd;
  c->map = map;
  c->held = -1;
  c->fmt.type = V4L2_BUF_TYPE_VIDEO_CAPTURE;
  if(ioctl(fd, VIDIOC_G_FMT, &c->fmt) < 0 ||
     (c->cam_format = v4l2cap_cam_format(c->fmt.pix.pixelformat)) == 0)
    return -1;
  memset(&req, 0, sizeof(req));
  req.count = CAM_BUFFER_COUNT;
  req.type = V4L2_BUF_TYPE_VIDEO_CAPTURE;
  req.memory = V4L2_MEMORY_MMAP;
  if(ioctl(fd, VIDIOC_REQBUFS, &req) < 0 || req.count != CAM_BUFFER_COUNT)
    return -1;
  return ioctl(fd, VIDIOC_STREAMON, &type);
}

// Give the held slot back to the capture queue (no-op if none is held).
static int
v4l2cap_qbuf(struct v4l2cap *c)
{
  struct v4l2_buffer b;

  if(c->held < 0)
    return 0;
  memset(&b, 0, sizeof(b));
  b.index = c->held;
  b.type = V4L2_BUF_TYPE_VIDEO_CAPTURE;
  b.memory = V4L2_MEMORY_MMAP;
  if(ioctl(c->fd, VIDIOC_QBUF, &b) < 0)
    return -1;
  c->held = -1;
  return 0;
}

// Queue the previous slot back, dequeue the next filled one and describe it
// in *hdr.  Returns the RAW10 pixels inside the mmap, or 0 on failure.
static const uchar *
v4l2cap_dqbuf(struct v4l2cap *c, struct cam_frame_hdr *hdr)
{
  struct v4l2_buffer b;

  if(v4l2cap_qbuf(c) < 0)
    return 0;
  memset(&b, 0, sizeof(b));
  b.type = V4L2_BUF_TYPE_VIDEO_CAPTURE;
  b.memory = V4L2_MEMORY_MMAP;
  if(ioctl(c->fd, VIDIOC_DQBUF, &b) < 0)
    return 0;
  c->held = b.index;
  if(b.index >= CAM_BUFFER_COUNT || b.bytesused > CAM_SLOT_BYTES ||
     (uint64)b.offset + b.bytesused > CAM_MMAP_BYTES)
    return 0;
  memset(hdr, 0, sizeof(*hdr));
  hdr->magic = CAM_MAGIC;
  hdr->width = c->fmt.pix.width;
  hdr->height = c->fmt.pix.height;
  hdr->bytesperline = c->fmt.pix.bytesperline;
  hdr->format = c->cam_format;
  hdr->data_bytes = b.bytesused;
  hdr->sequence = b.sequence;
  hdr->reserved = b.index;
  hdr->timestamp_us = b.timestamp_us;
  return c->map + b.offset;
}

#endif
