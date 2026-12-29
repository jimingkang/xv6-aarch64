#!/bin/zsh

set -u
unsetopt BG_NICE

port=25501
# Something is listening on the port when we cannot bind it.  Not lsof: run as
# the user it does not list sockets of other users' processes, so a QEMU started
# with sudo (needed to pass HID devices through usb-host) went unseen and this
# script started a second QEMU that failed on the monitor port.  Binding does not
# connect, so it never touches the GDB stub.
qemu_listening()
{
  ! /usr/bin/python3 -c '
import socket, sys
s = socket.socket()
s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
s.bind(("127.0.0.1", int(sys.argv[1])))' ${port} 2>/dev/null
}

# Reuse a QEMU GDB stub that was started manually, e.g.
#   make qemu-gdb QEMU="sudo qemu-system-aarch64"
if qemu_listening; then
  echo "QEMU_GDB_READY port=${port} existing=1"
  while qemu_listening; do
    sleep 1
  done
  exit 0
fi

# Only the readiness watcher may run in the background.  QEMU itself must stay
# in this task's foreground process group: its stdio chardev is the xv6 UART.
# If QEMU is launched with `make qemu-gdb &`, the integrated terminal may keep
# local echoing input while the background QEMU cannot read it.  That looks
# exactly like login accepted Enter but never woke up to print "Password:".
(
  for attempt in {1..1200}; do
    if qemu_listening; then
      echo "QEMU_GDB_READY port=${port} existing=0"
      exit 0
    fi
    sleep 0.1
  done
  echo "QEMU_GDB_ERROR port=${port} did not start listening"
  exit 1
) &

# Keep make/QEMU in the foreground so it owns the VS Code terminal input.
# Argument: the make target, qemu-gdb (default) or qemu-gdb-net.
exec make ${1:-qemu-gdb}
