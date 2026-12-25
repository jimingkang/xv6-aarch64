int
run_postmaster(uint workers)
{
  if(workers == 0 || workers > MAX_WORKERS){
    printf("mygres: workers must be between 1 and %d\n", MAX_WORKERS);
    return -1;
  }
  // Give up if restarting does not help, for example without a free port.
  for(uint quick = 0; quick < 5; ){
    uint64 start = clock_us();
    if(run_server(workers) < 0)
      return -1;
    quick = clock_us() - start < 5000000 ? quick + 1 : 0;
    usleep(200000);
  }
  printf("mygres: giving up after 5 quick failures\n");
  return -1;
}
