// Simulated SD card shared by the kernel stubs and the test driver.
#ifndef POWERCUT_CARD_H
#define POWERCUT_CARD_H

#define FS_SECTORS   8192            // 4 MiB ext2 partition
#define LOG_SECTORS  1100            // external journal
#define LOG_LBA      0
#define FS_LBA       4096
#define CARD_SECTORS (FS_LBA + FS_SECTORS)

int card_rw(unsigned lba, void *buf, int write);
int card_flush(void);
void card_panic(const char *msg) __attribute__((noreturn));
void card_log(const char *msg);
extern int card_is_root;             // a failed home write panics, as on a root fs

int  kfs_mount(void);                // runs journal recovery
int  kfs_unmount(void);
#endif
