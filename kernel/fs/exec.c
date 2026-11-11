#include <kernel/types.h>
#include <kernel/param.h>
#include "memlayout.h"
#include "aarch64.h"
#include <kernel/spinlock.h>
#include <kernel/proc.h>
#include <kernel/defs.h>
#include <kernel/mm.h>
#include <kernel/page.h>
#include <kernel/slab.h>
#include <kernel/elf.h>
#include <kernel/stat.h>
#include <kernel/fcntl.h>
#include <kernel/sleeplock.h>

extern struct proc *initproc;
#include <kernel/fs.h>
#include <kernel/file.h>
#include <kernel/vfs.h>
#include <kernel/mmu_trace.h>

// The executable is a locked inode of any mounted filesystem, read through
// its default file operations, inside a log transaction.
struct execsrc {
  struct inode *ip;
};

#define DYN_NAME_MAX    128

struct elf_image {
  uint64 base;
  uint64 end;
};

static int
srcread(struct execsrc *src, uint64 dst, uint off, uint n)
{
  return file_inode_read_locked(src->ip, 0, dst, off, n);
}

static void
srcclose(struct execsrc *src)
{
  if(src->ip){
    iunlockput(src->ip);
    end_op();
    src->ip = 0;
  }
}

// When the init process cannot find its program, show what the root
// directory actually holds (once): this tells a root partition from an old
// build, a foreign filesystem or a lookup failure apart.
static void
init_list_root(void)
{
  static int done;
  struct inode *dp;
  struct dirent de;
  int n = 0;

  if(done)
    return;
  done = 1;
  begin_op();
  if((dp = namei("/")) == 0){
    end_op();
    printf("exec: init: cannot look up \"/\"\n");
    return;
  }
  ilock(dp);
  printf("exec: init: \"/\" is inode %d type %d size %d; entries:",
         (int)dp->inum, dp->type, (int)dp->size);
  for(uint off = 0; n < 40; off += sizeof(de)){
    if(file_inode_read_locked(dp, 0, (uint64)&de, off, sizeof(de)) != sizeof(de))
      break;
    if(de.inum == 0)
      continue;
    char name[DIRSIZ + 1];
    memmove(name, de.name, DIRSIZ);
    name[DIRSIZ] = 0;
    printf(" %s", name);
    n++;
  }
  printf(n ? "\n" : " (none)\n");
  iunlockput(dp);
  end_op();
}

static int
srcopen(struct execsrc *src, char *path)
{
  begin_op();
  if((src->ip = namei(path)) == 0){
    end_op();
    return -1;
  }
  ilock(src->ip);
  if(src->ip->type != T_FILE){
    srcclose(src);
    return -1;
  }
  return 0;
}

static int loadseg(pagetable_t, uint64, struct execsrc *, uint64, uint64);
static int loadimage(pagetable_t, uint64 *, struct execsrc *, struct elfhdr *,
                     uint64, struct elf_image *);

// Return the interpreter pathname named by PT_INTERP.  Dynamic executables
// without an interpreter are rejected: libc loading and relocation belong to
// user-space ld.so, not to exec().
static int
readinterp(struct execsrc *src, struct elfhdr *elf, char *path, uint size)
{
  struct proghdr ph;
  int found = 0;

  if(size < 2)
    return -1;
  path[0] = 0;
  for(uint i = 0; i < elf->phnum; i++){
    uint64 off = elf->phoff + (uint64)i * sizeof(ph);
    if(off > 0xffffffffULL ||
       srcread(src, (uint64)&ph, off, sizeof(ph)) != sizeof(ph))
      return -1;
    if(ph.type != PT_INTERP)
      continue;
    if(found || ph.filesz < 2 || ph.filesz > size ||
       ph.off > 0xffffffffULL ||
       srcread(src, (uint64)path, ph.off, ph.filesz) != (int)ph.filesz ||
       path[ph.filesz - 1] != 0)
      return -1;
    found = 1;
  }
  return found ? 0 : -1;
}

#define MAXLOADS 16

// The file page that backs image page va, as a private file mapping of
// the PT_LOAD would map it (Linux elf_map): va lies in exactly one segment,
// no other segment touches the page, the segment's file offset is
// page-congruent with its address, and the page holds no BSS (bytes that
// must read as zero).  The page's bytes outside the segment are then just
// neighbouring file bytes, as on Linux.  Other pages are copied as before.
static int
image_file_page(struct proghdr *ld, int n, uint64 base, uint64 va, uint64 *index)
{
  int hit = -1;

  for(int i = 0; i < n; i++){
    uint64 s = base + ld[i].vaddr, e = s + ld[i].memsz;
    if(e <= va || s >= va + PGSIZE)
      continue;                      // does not touch this page
    if(hit >= 0)
      return 0;                      // two segments share the page
    hit = i;
  }
  if(hit < 0)
    return 0;
  uint64 s = base + ld[hit].vaddr;
  uint64 fend = s + ld[hit].filesz, mend = s + ld[hit].memsz;
  uint64 hi = va + PGSIZE < mend ? va + PGSIZE : mend;
  if(((ld[hit].vaddr - ld[hit].off) & (PGSIZE - 1)) != 0 || hi > fend)
    return 0;
  *index = (va >= s ? ld[hit].off + (va - s) : ld[hit].off - (s - va)) / PGSIZE;
  return 1;
}

static int __loadimage(pagetable_t, uint64 *, struct execsrc *, struct elfhdr *,
                       uint64, struct elf_image *, struct proghdr *);

// The PT_LOAD table lives in kmalloc() memory: exec runs on a one-page
// kernel stack and the filesystem read path below it needs the room.
static int
loadimage(pagetable_t pagetable, uint64 *psz, struct execsrc *src,
          struct elfhdr *elf, uint64 base, struct elf_image *img)
{
  struct proghdr *ld = kmalloc(MAXLOADS * sizeof(struct proghdr));
  int r;

  if(ld == 0)
    return -1;
  r = __loadimage(pagetable, psz, src, elf, base, img, ld);
  kfree(ld);
  return r;
}

static int
imagecontains(struct elf_image *img, uint64 addr, uint64 len)
{
  return addr >= img->base && addr + len >= addr && addr + len <= img->end;
}

static int
__loadimage(pagetable_t pagetable, uint64 *psz, struct execsrc *src,
            struct elfhdr *elf, uint64 base, struct elf_image *img,
            struct proghdr *ld)
{
  struct proghdr ph;
  uint64 maxend = 0, minstart = ~0ULL, end, va, index;
  int loads = 0, cached = 0;

  if(elf->phentsize != sizeof(ph) || elf->phnum == 0 ||
     elf->phoff + (uint64)elf->phnum * sizeof(ph) < elf->phoff)
    return -1;
  memset(img, 0, sizeof(*img));
  img->base = base;

  // GNU ld can place an RW PT_LOAD part way into a page.  Validate the ELF
  // alignment relationship, but do not impose xv6's old page-aligned-vaddr
  // restriction on PIE/shared images.
  for(uint i = 0; i < elf->phnum; i++){
    uint64 off = elf->phoff + (uint64)i * sizeof(ph);
    if(off > 0xffffffffULL ||
       srcread(src, (uint64)&ph, off, sizeof(ph)) != sizeof(ph))
      return -1;
    if(ph.type != ELF_PROG_LOAD)
      continue;
    if(loads == MAXLOADS)
      return -1;
    ld[loads++] = ph;
    if(ph.vaddr < minstart)
      minstart = ph.vaddr;
    if(ph.memsz < ph.filesz || ph.vaddr + ph.memsz < ph.vaddr ||
       base + ph.vaddr < base || ph.off + ph.filesz < ph.off ||
       ph.off + ph.filesz > 0xffffffffULL)
      return -1;
    if(ph.align > 1 && ((ph.align & (ph.align - 1)) != 0 ||
                        ((ph.vaddr - ph.off) & (ph.align - 1)) != 0))
      return -1;
    end = ph.vaddr + ph.memsz;
    if(end > maxend)
      maxend = end;
  }
  if(loads == 0 || base + maxend < base)
    return -1;
  if(base + minstart < PGROUNDUP(*psz))
    return -1;
  end = base + maxend;
  // Map every image page.  A page the file supplies whole maps the shared
  // page-cache page read-only + COW (Linux maps PT_LOAD as private file
  // mappings): all processes running this program or ld-xv6 share one copy
  // of its text and clean data, and a store (ld.so relocating .data/GOT)
  // gets a private copy from cow_break.  Edge pages and BSS get a zeroed
  // private page, filled below.  *psz first covers the whole range so that
  // exec's error path (uvmfree) releases whatever was mapped.
  va = PGROUNDUP(*psz);
  *psz = PGROUNDUP(end);
  img->end = end;
  for(; va < end; va += PGSIZE){
    char *mem = 0;
    uint64 flags = PTE_NORMAL | PTE_U;
    if(image_file_page(ld, loads, base, va, &index) &&
       (mem = pcache_exec_page(src->ip, index)) != 0){
      flags |= PTE_RO | PTE_COW;
      if(mappages(pagetable, va, PGSIZE, V2P(mem), flags) != 0){
        put_user_page(virt_to_page(mem));
        return -1;
      }
      cached++;
      if(MMUTRACE_PAGES()){
        pte_t *pte = walk(pagetable, va, 0);
        char ab[80];
        printf("mmu:   page: page cache pa %s (file page %d) -> VA %s (L3[%d] = %s %s RO+COW)\n",
               mmu_hx(V2P(mem)), (int)index, mmu_hx(va), (int)PX(3, va), mmu_hx(*pte),
               mmu_attr_str(*pte, ab, sizeof(ab)));
      }
      continue;
    }
    if((mem = kalloc()) == 0)
      return -1;
    memset(mem, 0, PGSIZE);
    if(mappages(pagetable, va, PGSIZE, V2P(mem), flags) != 0){
      kfree(mem);
      return -1;
    }
    if(MMUTRACE_PAGES()){
      pte_t *pte = walk(pagetable, va, 0);
      char ab[80];
      myproc()->mmu_pages++;
      printf("mmu:   page: kalloc pa %s -> VA %s (L3[%d] = %s %s, private: edge page / BSS)\n",
             mmu_hx(V2P(mem)), mmu_hx(va), (int)PX(3, va), mmu_hx(*pte), mmu_attr_str(*pte, ab, sizeof(ab)));
    }
  }
  if(MMUTRACE(2))
    printf("exec:   image at base %s: %d PT_LOAD, VA %s-%s: %d page-cache pages (RO+COW), %d private\n",
           mmu_hx(base), loads, mmu_hx(PGROUNDUP(base + minstart)), mmu_hx(*psz - 1), cached,
           (int)((*psz - PGROUNDUP(base + minstart)) / PGSIZE) - cached);

  // Copy each file-backed prefix into the private pages at its exact
  // virtual address; loadseg skips page-cache pages and handles a
  // non-page-aligned first byte.
  for(uint i = 0; i < elf->phnum; i++){
    uint64 off = elf->phoff + (uint64)i * sizeof(ph);
    if(srcread(src, (uint64)&ph, off, sizeof(ph)) != sizeof(ph))
      return -1;
    if(ph.type != ELF_PROG_LOAD || ph.filesz == 0)
      continue;
    if(MMUTRACE(2))
      printf("exec:   LOAD VA %s memsz %s filesz %s file off %s flags %s%s%s (mapped RWX: no per-segment permissions)\n",
             mmu_hx(base + ph.vaddr), mmu_hx(ph.memsz), mmu_hx(ph.filesz), mmu_hx(ph.off),
             (ph.flags & 4) ? "R" : "-", (ph.flags & 2) ? "W" : "-", (ph.flags & 1) ? "X" : "-");
    if(loadseg(pagetable, base + ph.vaddr, src, ph.off, ph.filesz) < 0)
      return -1;
  }
  return 0;
}

int
exec(char *path, char **argv)
{
  char *s, *last;
  uint64 argc, sz = 0, sp, ustack[MAXARG + 18], stackbase;
  struct elfhdr elf;
  struct execsrc src = { 0 };
  struct execsrc interpsrc = { 0 };
  struct elfhdr interpelf;
  struct elf_image mainimg;
  struct elf_image interpimg;
  char interp[DYN_NAME_MAX];
  uint64 initial_entry = 0;
  int dynamic = 0;
  pagetable_t pagetable = 0, oldpagetable;
  struct proc *p = myproc();
  struct vmspace *vm = p->vm, *newvm = 0;
  int shared;

  // Replacing a shared address space underneath another thread is unsafe.
  // This first implementation requires callers to join all other threads
  // before exec. execing closes the race with a concurrent clone().
  // Sharers outside the thread group (a CLONE_VM | CLONE_VFORK parent) are
  // left alone: the new image gets a fresh private vmspace instead.
  acquire(&vm->lock);
  shared = vm->refcount != 1;
  if(vm->execing){
    release(&vm->lock);
    return -1;
  }
  if(!shared)
    vm->execing = 1;
  release(&vm->lock);
  if(shared && !thread_group_alone(p))
    return -1;

  if(srcopen(&src, path) < 0){
    if(p == initproc){
      printf("exec: init: %s not found (or not a regular file)\n", path);
      init_list_root();
    }
    if(!shared){
      acquire(&vm->lock);
      vm->execing = 0;
      release(&vm->lock);
    }
    return -1;
  }

  // Check ELF header
  if(srcread(&src, (uint64)&elf, 0, sizeof(elf)) != sizeof(elf))
    goto bad;
  if(elf.magic != ELF_MAGIC || elf.elf[0] != 2 || elf.elf[1] != 1 ||
     elf.machine != EM_AARCH64 ||
     (elf.type != ET_EXEC && elf.type != ET_DYN)){
    if(p == initproc)
      printf("exec: init: %s is not an AArch64 ELF executable\n", path);
    goto bad;
  }
  dynamic = elf.type == ET_DYN;
  if(MMUTRACE(2)){
    printf("exec: %s pid %d: inode %d, %d bytes, %s ELF, entry %s, %d program headers\n",
           path, p->pid, (int)src.ip->inum, (int)src.ip->size, dynamic ? "ET_DYN" : "ET_EXEC",
           mmu_hx(elf.entry), elf.phnum);
    p->mmutrace = MMUTRACE(3);
    p->mmu_tables = p->mmu_pages = 0;
  }
  interp[0] = 0;
  if(dynamic && readinterp(&src, &elf, interp, sizeof(interp)) < 0){
    printf("exec: dynamic %s has no valid PT_INTERP\n", path);
    goto bad;
  }

  if((pagetable = uvmcreate()) == 0)
    goto bad;

  if(loadimage(pagetable, &sz, &src, &elf, 0, &mainimg) < 0)
    goto bad;
  srcclose(&src);

  // Linux-style division of responsibility: exec maps the PIE and the ELF
  // interpreter named by PT_INTERP, but does not open libc, resolve symbols,
  // or apply dynamic relocations.  The interpreter receives main-image facts
  // in auxv and performs all of that after entering EL0.
  if(dynamic){
    uint64 interpbase = PGROUNDUP(sz);
    if(srcopen(&interpsrc, interp) < 0){
      printf("exec: cannot open interpreter %s\n", interp);
      goto bad;
    }
    if(srcread(&interpsrc, (uint64)&interpelf, 0, sizeof(interpelf)) !=
         sizeof(interpelf) ||
       interpelf.magic != ELF_MAGIC || interpelf.elf[0] != 2 ||
       interpelf.elf[1] != 1 || interpelf.machine != EM_AARCH64 ||
       interpelf.type != ET_DYN ||
       loadimage(pagetable, &sz, &interpsrc, &interpelf, interpbase,
                 &interpimg) < 0){
      printf("exec: invalid interpreter %s\n", interp);
      goto bad;
    }
    initial_entry = interpbase + interpelf.entry;
    srcclose(&interpsrc);
    printf("exec: %s -> interpreter %s\n", path, interp);
  } else {
    initial_entry = mainimg.base + elf.entry;
  }

  if(!imagecontains(&mainimg, mainimg.base + elf.entry, 1))
    goto bad;

  p = myproc();
  uint64 oldsz;

  // Allocate one inaccessible guard page followed by a multi-page user
  // stack.  One 4 KiB page was enough for the original tiny xv6 commands,
  // but is too small for networking/crypto applications such as tftp and
  // sshd, whose local packet buffers and printf/write call chains overlap.
  sz = PGROUNDUP(sz);
  uint64 sz1;
  if((sz1 = uvmalloc(pagetable, sz,
                     sz + (USTACKPAGES + 1)*PGSIZE)) == 0)
    goto bad;
  sz = sz1;
  uvmclear(pagetable, sz-(USTACKPAGES + 1)*PGSIZE);
  sp = sz;
  stackbase = sp - USTACKPAGES*PGSIZE;
  if(MMUTRACE(2))
    printf("exec:   stack: guard page VA %s (PTE_U cleared), stack VA %s-%s\n",
           mmu_hx(sz-(USTACKPAGES + 1)*PGSIZE), mmu_hx(stackbase), mmu_hx(sz - 1));

  // Push argument strings, prepare rest of stack in ustack.
  for(argc = 0; argv[argc]; argc++) {
    if(argc >= MAXARG)
      goto bad;
    sp -= strlen(argv[argc]) + 1;
    sp -= sp % 16; // AArch64 user SP must be 16-byte aligned
    if(sp < stackbase)
      goto bad;
    if(copyout(pagetable, sp, argv[argc], strlen(argv[argc]) + 1) < 0)
      goto bad;
    ustack[argc] = sp;
  }
  ustack[argc] = 0;

  // argv is followed by an empty environment and a Linux-compatible auxv.
  // ld.so discovers the already mapped main executable exclusively through
  // this user ABI; it receives no kernel pointer or private exec structure.
  uint64 words = argc + 1;
  ustack[words++] = 0;                         // envp[0]
  if(dynamic){
    ustack[words++] = 3; ustack[words++] = mainimg.base + elf.phoff; // AT_PHDR
    ustack[words++] = 4; ustack[words++] = elf.phentsize;             // AT_PHENT
    ustack[words++] = 5; ustack[words++] = elf.phnum;                 // AT_PHNUM
    ustack[words++] = 6; ustack[words++] = PGSIZE;                    // AT_PAGESZ
    ustack[words++] = 7; ustack[words++] = interpimg.base;            // AT_BASE
    ustack[words++] = 9; ustack[words++] = mainimg.base + elf.entry;  // AT_ENTRY
  }
  ustack[words++] = 0; ustack[words++] = 0;                           // AT_NULL

  // Push argv[], empty envp, and auxv in one contiguous initial-stack table.
  sp -= words * sizeof(uint64);
  sp -= sp % 16;
  if(sp < stackbase)
    goto bad;
  if(copyout(pagetable, sp, (char *)ustack, words*sizeof(uint64)) < 0)
    goto bad;

  // arguments to user main(argc, argv)
  // argc is returned via the system call return
  // value, which goes in x0.
  p->trapframe->x1 = sp;
  if(MMUTRACE(3))
    printf("exec:   argv: %d strings + argv[]/envp/auxv %d words copied to VA %s-%s\n",
           (int)argc, (int)words, mmu_hx(sp), mmu_hx(sz - 1));

  // Last steps that can fail: the private vmspace for a CLONE_VM caller and,
  // as Linux unshare_files(), a private descriptor table.
  if(shared && (newvm = vmspace_wrap(pagetable, sz)) == 0)
    goto bad;
  if(unshare_files() < 0){
    if(newvm)
      vmspace_discard(newvm);
    newvm = 0;
    goto bad;
  }

  // Save program name for debugging.
  for(last=s=path; *s; s++)
    if(*s == '/')
      last = s+1;
  safestrcpy(p->name, last, sizeof(p->name));
    
  // Commit to the user image.
  if(shared){
    // The old vmspace and its mmap() regions stay with their other users;
    // switchuvm() below moves this CPU off it before our reference is
    // dropped.
    oldpagetable = 0;
    oldsz = 0;
    p->vm = newvm;
  } else {
    // mmap() regions belong to the replaced address space: unmap them
    // (writing dirty shared pages back) while the old page table is still
    // installed.
    exit_mmap(vm);
    acquire(&vm->lock);
    oldpagetable = vm->pagetable;
    oldsz = vm->sz;
    vm->pagetable = pagetable;
    vm->sz = sz;
    vm->start_brk = sz;
    vm->brk = sz;
    vm->execing = 0;
    release(&vm->lock);
  }
  p->trapframe->elr = initial_entry; // dynamic: ld.so; static: main
  p->trapframe->spsr = 0;     // switch to EL0
  p->trapframe->sp = sp; // initial stack pointer
  // The new image must not see the old one's FP/SIMD registers.
  memset(&p->fpsimd, 0, sizeof(p->fpsimd));
  fpsimd_load(&p->fpsimd);
  // Debug trace (normally disabled): installed entry point and user stack.
  // printf("exec: path=%s entry=%p sz=%p sp=%p\n",
  //        path, elf.entry, sz, sp);
  uvmsync_icache(pagetable, sz);
  switchuvm(p);
  if(MMUTRACE(2)){
    printf("exec: %s pid %d: sz %s sp %s entry %s, %d table pages + %d user pages, TTBR0 = root %s%s\n",
           path, p->pid, mmu_hx(sz), mmu_hx(sp), mmu_hx(initial_entry), p->mmu_tables,
           p->mmu_pages, mmu_hx(V2P(pagetable)), oldpagetable ? ", old image freed" : "");
    p->mmutrace = 0;
  }
#if VM_TRACE
  // A fork child still contains its parent's image.  Delay the process's one
  // creation snapshot until its first successful exec has installed the
  // image it will actually run (for example /bin/ls rather than "sh").
  if(!p->vm_trace_exec_printed){
    p->vm_trace_exec_printed = 1;
    procvmtrace(p, "exec-image:first");
  }
#endif
  if(shared){
    vmspace_leave(vm);       // now off the old page table
    vmspace_put(vm);
  }
  else
    uvmfree(oldpagetable, oldsz);
  // A vfork parent may run again: the child no longer uses its memory.
  vfork_done(p);

  return argc; // this ends up in x0, the first argument to main(argc, argv)

 bad:
  p->mmutrace = 0;
  if(!shared){
    acquire(&vm->lock);
    vm->execing = 0;
    release(&vm->lock);
  }
  if(pagetable)
    uvmfree(pagetable, sz);
  srcclose(&src);
  srcclose(&interpsrc);
  return -1;
}

// Load a program segment into already allocated pages.  va may be unaligned,
// as required by ordinary GNU ld PIE/shared-object PT_LOAD layouts.
// Returns 0 on success, -1 on failure.
static int
loadseg(pagetable_t pagetable, uint64 va, struct execsrc *src,
        uint64 offset, uint64 sz)
{
  uint64 i, n, pageva, pageoff, kva;

  for(i = 0; i < sz; i += n){
    pageva = PGROUNDDOWN(va + i);
    pageoff = va + i - pageva;
    n = PGSIZE - pageoff;
    if(n > sz - i)
      n = sz - i;
    pte_t *pte = walk(pagetable, pageva, 0);
    if(pte && (*pte & PTE_COW))
      continue;                 // a page-cache page: already the file's bytes
    kva = uva2ka(pagetable, pageva);
    if(kva == 0)
      panic("loadseg: address should exist");
    if(offset + i > 0xffffffffULL || n > 0xffffffffULL ||
       srcread(src, kva + pageoff, offset+i, n) != n)
      return -1;
    if(MMUTRACE_PAGES())
      printf("exec:   read file off %s -> VA %s (pa %s) %d bytes\n", mmu_hx(offset + i),
             mmu_hx(va + i), mmu_hx(V2P(kva) + pageoff), (int)n);
  }
  
  return 0;
}
