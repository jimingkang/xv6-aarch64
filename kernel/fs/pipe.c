#include <kernel/types.h>
#include "aarch64.h"
#include <kernel/defs.h>
#include <kernel/param.h>
#include <kernel/spinlock.h>
#include <kernel/proc.h>
#include <kernel/fs.h>
#include <kernel/sleeplock.h>
#include <kernel/file.h>
#include <kernel/device.h>
#include <kernel/epoll.h>
#include <kernel/wait.h>
#include <kernel/slab.h>

#define PIPESIZE 512

struct pipe {
  struct spinlock lock;
  char data[PIPESIZE];
  uint nread;     // number of bytes read
  uint nwrite;    // number of bytes written
  int readopen;   // read fd is still open
  int writeopen;  // write fd is still open
  struct file *readfile;
  struct file *writefile;
  struct wait_queue_head pollwq;  // poll() and epoll on either end
};

static struct kmem_cache pipe_cache;

void
pipeinit(void)
{
  if(kmem_cache_init(&pipe_cache, "pipe_cache", sizeof(struct pipe), 16) < 0)
    panic("pipe slab cache");
}

static int pipe_fread(struct file *f, int user_dst, uint64 addr, int n);
static int pipe_fwrite(struct file *f, int user_src, uint64 addr, int n);
static void pipe_release(struct file *f);
static int pipe_poll(struct file *f, int events, struct poll_table *pt);

static const struct file_operations pipe_file_ops = {
  .fread = pipe_fread,
  .fwrite = pipe_fwrite,
  .release = pipe_release,
  .poll = pipe_poll,
};

int
pipealloc(struct file **f0, struct file **f1)
{
  struct pipe *pi;

  pi = 0;
  *f0 = *f1 = 0;
  if((*f0 = filealloc()) == 0 || (*f1 = filealloc()) == 0)
    goto bad;
  if((pi = kmem_cache_alloc(&pipe_cache)) == 0)
    goto bad;
  pi->readopen = 1;
  pi->writeopen = 1;
  pi->nwrite = 0;
  pi->nread = 0;
  initlock(&pi->lock, "pipe");
  init_waitqueue_head(&pi->pollwq);
  (*f0)->type = FD_PIPE;
  (*f0)->readable = 1;
  (*f0)->writable = 0;
  (*f0)->pipe = pi;
  (*f0)->f_op = &pipe_file_ops;
  (*f1)->type = FD_PIPE;
  (*f1)->readable = 0;
  (*f1)->writable = 1;
  (*f1)->pipe = pi;
  (*f1)->f_op = &pipe_file_ops;
  pi->readfile = *f0;
  pi->writefile = *f1;
  return 0;

 bad:
  if(pi)
    kmem_cache_free(&pipe_cache, pi);
  if(*f0)
    fileclose(*f0);
  if(*f1)
    fileclose(*f1);
  return -1;
}

void
pipeclose(struct pipe *pi, int writable)
{
  acquire(&pi->lock);
  if(writable){
    pi->writeopen = 0;
    pi->writefile = 0;
    wakeup(&pi->nread);
  } else {
    pi->readopen = 0;
    pi->readfile = 0;
    wakeup(&pi->nwrite);
  }
  if(pi->readopen == 0 && pi->writeopen == 0){
    // Nobody waits on pollwq: a waiter holds one of the two files open.
    release(&pi->lock);
    kmem_cache_free(&pipe_cache, pi);
  } else {
    // With the lock, so that the other end cannot close and free pi first.
    wake_up_poll(&pi->pollwq);
    release(&pi->lock);
  }
}

int
pipewrite(struct pipe *pi, uint64 addr, int n)
{
  int i = 0;
  struct proc *pr = myproc();

  acquire(&pi->lock);
  while(i < n){
    if(pi->readopen == 0 || pr->killed){
      release(&pi->lock);
      return -1;
    }
    if(pi->nwrite == pi->nread + PIPESIZE){ //DOC: pipewrite-full
      wakeup(&pi->nread);
      sleep(&pi->nwrite, &pi->lock);
    } else {
      char ch;
      if(copyin(pr->vm->pagetable, &ch, addr + i, 1) == -1)
        break;
      pi->data[pi->nwrite++ % PIPESIZE] = ch;
      i++;
    }
  }
  wakeup(&pi->nread);
  wake_up_poll(&pi->pollwq);
  release(&pi->lock);

  return i;
}

int
piperead(struct pipe *pi, uint64 addr, int n)
{
  int i;
  struct proc *pr = myproc();
  char ch;

  acquire(&pi->lock);
  while(pi->nread == pi->nwrite && pi->writeopen){  //DOC: pipe-empty
    if(pr->killed){
      release(&pi->lock);
      return -1;
    }
    sleep(&pi->nread, &pi->lock); //DOC: piperead-sleep
  }
  for(i = 0; i < n; i++){  //DOC: piperead-copy
    if(pi->nread == pi->nwrite)
      break;
    ch = pi->data[pi->nread++ % PIPESIZE];
    if(copyout(pr->vm->pagetable, addr + i, &ch, 1) == -1)
      break;
  }
  wakeup(&pi->nwrite);  //DOC: piperead-wakeup
  wake_up_poll(&pi->pollwq);
  release(&pi->lock);
  return i;
}

static int
pipe_fread(struct file *f, int user_dst, uint64 addr, int n)
{
  if(!user_dst)
    return -1;
  return piperead(f->pipe, addr, n);
}

static int
pipe_fwrite(struct file *f, int user_src, uint64 addr, int n)
{
  if(!user_src)
    return -1;
  return pipewrite(f->pipe, addr, n);
}

static void
pipe_release(struct file *f)
{
  pipeclose(f->pipe, f->writable);
}

static int
pipe_poll(struct file *f, int events, struct poll_table *pt)
{
  struct pipe *pi = f->pipe;
  int ready = 0;
  acquire(&pi->lock);
  poll_wait(f, &pi->pollwq, pt);
  if(f->readable && (events & EPOLLIN) &&
     (pi->nread != pi->nwrite || !pi->writeopen))
    ready |= EPOLLIN;
  if(f->writable && (events & EPOLLOUT) && pi->readopen &&
     pi->nwrite != pi->nread + PIPESIZE)
    ready |= EPOLLOUT;
  if((f->readable && !pi->writeopen) || (f->writable && !pi->readopen))
    ready |= EPOLLERR;
  release(&pi->lock);
  return ready;
}
