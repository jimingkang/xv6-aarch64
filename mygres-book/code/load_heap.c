static int
load_heap(struct shm_state *s)
{
  int fd = open(DB_PATH, O_RDONLY);
  if(fd < 0)
    return -1;
  uint page = 0;
  while(page < HEAP_PAGES &&
        pread(fd, &s->pages[page], PAGE_SIZE,
              heap_page_offset(page)) == PAGE_SIZE)
    page++;
  close(fd);
  for(uint i = 0; i < page; i++)
    if(!page_usable(&s->pages[i])){
      printf("mygres: heap page %d is corrupt\n", i);
      return -1;
    }
  return page == HEAP_PAGES ? 0 : -1;
}
