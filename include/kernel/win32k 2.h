#ifndef XV6_WIN32K_H
#define XV6_WIN32K_H

#include <kernel/types.h>

// The display comes from the vc4 KMS driver: see <kernel/drm_client.h>.

// Window manager (drivers/video/win32k.c).
void win32k_input_event(uint16 type, uint16 code, int value);
void win32k_pointer_device(int present);
void win32k_exit(int tgid);
int  win32k_owns_input(void);   // a session is up: keys are not for the tty

#endif
