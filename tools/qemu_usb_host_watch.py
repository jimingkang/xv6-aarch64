#!/usr/bin/env python3
"""Forward USB devices plugged into this Mac to the running xv6 QEMU, and unplug them again.

`make qemu` / `make qemu-gdb` start QEMU with an empty usb-hub (hub0, root port 1) and a monitor
on tcp 127.0.0.1:4444.  This script polls the macOS USB tree (ioreg -p IOUSB) once a second:

  device appears on the Mac   ->  device_add usb-host,vendorid=..,productid=..,bus=usb-bus.0,port=1.N,id=h...
  device disappears           ->  device_del h...

so xv6's dwc2 hub monitor (ch7 on hub0's status endpoint) sees a real connect / disconnect on
hub0 port N, exactly like plugging into the Pi.

Which devices are forwarded:
  * by default only devices plugged in after the watcher started -- the Mac's own keyboard,
    the CP2102 serial console and everything else already present are left alone;
  * --match VID:PID forwards a device even if it was already plugged in (repeatable);
  * hubs (class 9) are never forwarded; the devices behind a newly plugged hub are.
If QEMU restarts, every device that should be forwarded is added again.

macOS caveat: QEMU's usb-host uses libusb, which must claim the device from macOS.  Most
non-HID devices (serial adapters, mass storage that is not mounted, vendor devices) work as
the user.  Keyboards, mice and receivers are held by the HID driver: as a normal user QEMU
prints "libusb ... ACCESS" in its own terminal and the guest sees nothing (or a connect with no
working endpoints).  Running QEMU with sudo usually lets libusb detach the HID driver; the Mac
then loses that device until it is unplugged.

    python3 tools/qemu_usb_host_watch.py                    # forward newly plugged devices
    python3 tools/qemu_usb_host_watch.py --match 046d:c534  # also the receiver already plugged in
    python3 tools/qemu_usb_host_watch.py --list             # print the Mac's USB devices and exit

VS Code: the debug configurations start this next to `make qemu-gdb` (task "xv6: QEMU GDB server +
host USB hotplug" in .vscode/tasks.json, with --exit-with-qemu).
"""
import argparse
import plistlib
import re
import socket
import subprocess
import sys
import time

HUB_PORTS = range(1, 9)        # QEMU usb-hub has 8 downstream ports: 1.1 .. 1.8


def log(*a):
    print(time.strftime('%H:%M:%S'), *a, flush=True)


# ------------------------------------------------------------------ the Mac's USB tree
def host_devices():
    """{locationID: dict(vid, pid, cls, name, loc)} for every USB device, hubs included"""
    out = subprocess.run(['ioreg', '-p', 'IOUSB', '-l', '-w0', '-a'], capture_output=True, check=True).stdout
    devs = {}

    def walk(e):
        if 'idVendor' in e and 'locationID' in e:
            loc = e['locationID']
            devs[loc] = dict(vid=e['idVendor'], pid=e['idProduct'], cls=e.get('bDeviceClass', 0), loc=loc,
                             name=e.get('USB Product Name') or e.get('IORegistryEntryName', '?'))
        for c in e.get('IORegistryEntryChildren', []):
            walk(c)

    walk(plistlib.loads(out))
    return devs


def desc(d):
    return f'{d["vid"]:04x}:{d["pid"]:04x} {d["name"]} @0x{d["loc"]:08x}'


def qid(d):
    return f'h{d["loc"]:08x}'


# ------------------------------------------------------------------ QEMU monitor
class Monitor:
    def __init__(self, port):
        self.port = port

    def cmd(self, line):
        """one command per connection, so `nc 127.0.0.1 4444` can be used in between"""
        s = socket.create_connection(('127.0.0.1', self.port), timeout=2)
        try:
            buf = b''
            while not buf.endswith(b'(qemu) '):
                c = s.recv(4096)
                if not c:
                    raise ConnectionError('monitor closed (another client connected?)')
                buf += c
            s.sendall(line.encode() + b'\n')
            buf = b''
            while not buf.rstrip(b' ').endswith(b'(qemu)'):
                c = s.recv(4096)
                if not c:
                    break
                buf += c
        finally:
            s.close()
        text = re.sub(r'\x1b\[[0-9;]*[A-Za-z]', '', buf.decode(errors='replace')).replace('\r', '')
        i = text.rfind(line)          # the monitor echoes the line while redrawing it key by key
        if i >= 0:
            text = text[i + len(line):]
        return '\n'.join(l for l in text.split('\n') if l.strip() and not l.startswith('(qemu)')).strip()


def used_ports(info_usb):
    return {int(m.group(1)) for m in re.finditer(r'Port 1\.(\d+)\b', info_usb)}


def forwarded(info_usb):
    """{qid: port} of the devices this watcher (or an earlier run of it) put on hub0"""
    return {m.group(2): int(m.group(1)) for m in re.finditer(r'Port 1\.(\d+),.*ID: (h[0-9a-f]{8})\b', info_usb)}


# ------------------------------------------------------------------ main loop
def main():
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('--port', type=int, default=4444, help='QEMU monitor TCP port (make QEMU_MON_PORT)')
    ap.add_argument('--match', action='append', default=[], metavar='VID:PID',
                    help='always forward this device, even if it was plugged in before the watcher started')
    ap.add_argument('--interval', type=float, default=1.0)
    ap.add_argument('--exit-with-qemu', action='store_true',
                    help='wait for QEMU, and exit once its monitor goes away (for the VS Code debug task)')
    ap.add_argument('--list', action='store_true', help='print the Mac USB devices and exit')
    a = ap.parse_args()

    match = {tuple(int(x, 16) for x in m.split(':')) for m in a.match}
    devs = host_devices()
    if a.list:
        for d in sorted(devs.values(), key=lambda d: d['loc']):
            print(('hub ' if d['cls'] == 9 else '    ') + desc(d))
        return

    baseline = set(devs)
    for d in devs.values():
        if (d['vid'], d['pid']) in match:
            log('will forward (--match)', desc(d))
    mon = Monitor(a.port)
    up = False          # monitor reachable on the previous poll
    names = {}          # qid -> desc, for the log
    failed = set()      # qids whose device_add failed in this QEMU instance: retried only after a re-plug
    print(f'USB_WATCH_READY monitor=127.0.0.1:{a.port} ignoring {len(baseline)} devices already plugged in', flush=True)

    while True:
        try:
            devs = host_devices()
        except subprocess.CalledProcessError as e:
            log('ioreg failed:', e)
            time.sleep(a.interval)
            continue
        for loc in list(baseline):           # a baseline device that is unplugged counts as new when it comes back
            if loc not in devs:
                baseline.discard(loc)
        want = {qid(d): d for loc, d in devs.items()
                if d['cls'] != 9 and (loc not in baseline or (d['vid'], d['pid']) in match)}
        failed &= set(want)

        try:
            info = mon.cmd('info usb')
        except (OSError, ConnectionError) as e:
            if up:
                log('QEMU monitor gone:', e)
                failed.clear()
                if a.exit_with_qemu:
                    return
            up = False
            time.sleep(a.interval)
            continue
        if not up:
            log('QEMU monitor up on', a.port)
            up = True
            if 'hub0' not in info:
                log('warning: no hub0 in "info usb" -- was QEMU started with QEMU_USB_HOTPLUG=0?')

        have = forwarded(info)     # what QEMU has now: survives a restart of this script
        for i, port in have.items():
            if i not in want:
                r = mon.cmd(f'device_del {i}')
                log('unplugged on the Mac:', names.get(i, i), f'-> device_del {i} (hub0 port {port})', ('-> ' + r) if r else '')
        for i, d in want.items():
            names[i] = desc(d)
            if i in have or i in failed:
                continue
            free = [p for p in HUB_PORTS if p not in used_ports(info)]
            if not free:
                log('hub0 is full, not forwarding', desc(d))
                failed.add(i)
                continue
            c = (f'device_add usb-host,vendorid=0x{d["vid"]:04x},productid=0x{d["pid"]:04x},'
                 f'bus=usb-bus.0,port=1.{free[0]},id={i}')
            r = mon.cmd(c)
            err = [l for l in r.split('\n') if l.startswith('Error')]
            if err:
                log('plugged in on the Mac:', desc(d), '->', c, '-> FAILED:', ' '.join(err))
                failed.add(i)
                continue
            log('plugged in on the Mac:', desc(d), f'-> hub0 port {free[0]} ({c})')
            info = mon.cmd('info usb')
        time.sleep(a.interval)


if __name__ == '__main__':
    try:
        main()
    except KeyboardInterrupt:
        pass
