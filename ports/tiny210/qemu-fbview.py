#!/usr/bin/env python3
"""Live view of the TINY210_QEMU screen, with the mouse forwarded.

QEMU's cubieboard has no display controller: the stand-in build points s3c-fb
and the FIMD KMS driver at a register block that is plain RAM, so whatever
win32k (or fbcon, drmtest) scans out only exists in guest memory.  This
script reads it through the QEMU monitor and serves it to a browser page:

  xp /1wx 0x484000a0        VIDW00ADD0B0: the KMS slot window 0 scans out
  pmemsave <slot> <bytes>   copy that slot to a file (BGRX, 640x480)

Moving and clicking on the page sends mouse_move / mouse_button to the
monitor, which reach xv6 through the usb-mouse on usb-bus.0.

  GDB_WAIT=0 ports/tiny210/qemu-usb-debug.sh none -device usb-mouse,bus=usb-bus.0,id=m
  python3 ports/tiny210/qemu-fbview.py          # then open http://localhost:8210

The pointer position is read back from win32k's mx/my (symbols from
--elf), so run it from the repository root against the running build.

The monitor is a single TCP connection: while this runs, `nc localhost 4444`
cannot connect; use the "monitor" box on the page instead.
"""
import argparse, json, os, re, socket, struct, tempfile, threading, time, zlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
ap.add_argument("--monitor", default="127.0.0.1:4444", help="QEMU monitor host:port")
ap.add_argument("--port", type=int, default=8210, help="HTTP port")
ap.add_argument("--width", type=int, default=640)
ap.add_argument("--height", type=int, default=480)
ap.add_argument("--elf", default="build/tiny210-qemu-usb/kernel.elf",
                help="kernel.elf of the running build (for win32k's pointer position)")
ap.add_argument("--fimd", type=lambda s: int(s, 0), default=0x48400000,
                help="emulated FIMD register block (DRAM_BASE + 132 MiB)")
args = ap.parse_args()
W, H = args.width, args.height
VIDW00ADD0B0 = args.fimd + 0xA0
PROMPT = b"(qemu) "


class Monitor:
    def __init__(self, addr):
        host, port = addr.rsplit(":", 1)
        self.s = socket.create_connection((host, int(port)))
        self.lock = threading.Lock()
        self.buf = b""
        self._until_prompt()

    def _until_prompt(self):
        while PROMPT not in self.buf:
            d = self.s.recv(65536)
            if not d:
                raise SystemExit("qemu-fbview: monitor closed (QEMU exited?)")
            self.buf += d
        out, self.buf = self.buf.split(PROMPT, 1)
        out = out.split(b"\r\n", 1)[1] if b"\r\n" in out else b""   # drop the echoed command line
        return re.sub(rb"\x1b\[[0-9;]*[A-Za-z]", b"", out).decode(errors="replace")

    def cmd(self, line):
        with self.lock:
            self.s.sendall(line.encode() + b"\n")
            return self._until_prompt()


mon = Monitor(args.monitor)
raw = os.path.join(tempfile.mkdtemp(prefix="qemu-fbview-"), "fb.raw")
last_b = [0]


def elf_symbols(path, names):
    """Addresses of the named symbols in an ELF32 little-endian file."""
    d = open(path, "rb").read()
    shoff, = struct.unpack_from("<I", d, 0x20)
    shentsize, shnum = struct.unpack_from("<HH", d, 0x2E)
    sh = [struct.unpack_from("<10I", d, shoff + i * shentsize) for i in range(shnum)]
    found = {}
    for s in sh:
        if s[1] != 2:                       # SHT_SYMTAB
            continue
        strtab = sh[s[6]][4]
        for o in range(s[4], s[4] + s[5], 16):
            nm, val = struct.unpack_from("<II", d, o)
            n = d[strtab + nm:d.index(b"\0", strtab + nm)].decode()
            if n in names:
                if n in found and found[n] != val:
                    raise SystemExit(f"qemu-fbview: symbol {n} is not unique in {path}")
                found[n] = val
    return found


# win32k keeps the pointer in "static int mx, my".  The usb-mouse is
# relative and events can be lost on the way (QEMU's HID queue), so the page
# position is reached by reading mx/my back and sending the difference.
SYM = elf_symbols(args.elf, {"mx", "my"})
if len(SYM) != 2:
    raise SystemExit(f"qemu-fbview: mx/my not found in {args.elf}")


def peek(addr):
    m = re.search(r":\s*(0x[0-9a-fA-F]+)", mon.cmd(f"xp /1wx {addr:#x}"))
    v = int(m.group(1), 16) if m else 0
    return v - (1 << 32) if v >= 1 << 31 else v


def frame_png():
    out = mon.cmd(f"xp /1wx {VIDW00ADD0B0:#x}")
    m = re.search(r":\s*(0x[0-9a-fA-F]+)", out)
    slot = int(m.group(1), 16) if m else 0
    if not slot:
        return None
    mon.cmd(f'pmemsave {slot:#x} {W * H * 4} "{raw}"')
    data = open(raw, "rb").read()
    if len(data) != W * H * 4:
        return None
    return png_from_bgrx(data)


def png_from_bgrx(data):
    """XRGB8888 (bytes B, G, R, X) to PNG, standard library only."""
    rgb = bytearray(W * H * 3)
    rgb[0::3] = data[2::4]
    rgb[1::3] = data[1::4]
    rgb[2::3] = data[0::4]
    row = W * 3
    raw = b"".join(b"\0" + rgb[y * row:(y + 1) * row] for y in range(H))

    def chunk(tag, body):
        return (struct.pack(">I", len(body)) + tag + body
                + struct.pack(">I", zlib.crc32(tag + body) & 0xFFFFFFFF))
    return (b"\x89PNG\r\n\x1a\n"
            + chunk(b"IHDR", struct.pack(">IIBBBBB", W, H, 8, 2, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(raw, 1)) + chunk(b"IEND", b""))


def move_to(x, y):
    x = max(0, min(W - 1, int(x)))
    y = max(0, min(H - 1, int(y)))
    for _ in range(6):
        dx, dy = x - peek(SYM["mx"]), y - peek(SYM["my"])
        if not dx and not dy:
            return
        while dx or dy:
            sx, sy = max(-100, min(100, dx)), max(-100, min(100, dy))
            mon.cmd(f"mouse_move {sx} {sy}")
            dx -= sx; dy -= sy
        time.sleep(0.03)                    # let the guest poll the HID report


PAGE = """<!DOCTYPE html><html><head><meta charset="utf-8"><title>xv6 tiny210 QEMU screen</title>
<style>body{font:13px system-ui;margin:12px;background:#222;color:#ddd}
img{image-rendering:pixelated;cursor:crosshair;border:1px solid #555;display:block}
input{width:%dpx;font:12px monospace}pre{white-space:pre-wrap;max-width:%dpx}</style></head><body>
<img id="fb" width="%d" height="%d" draggable="false">
<p>Move, click, double-click and drag on the picture: they go to xv6 through the QEMU usb-mouse.
Right button = button 2. The picture is the slot FIMD window 0 scans out.</p>
<input id="cmd" placeholder="monitor command, e.g. info usb (Enter)"><pre id="out"></pre>
<script>
const img=document.getElementById('fb');let busy=false,q=[],buttons=0;
function next(){fetch('/fb.png?'+Date.now()).then(r=>r.ok?r.blob():null).then(b=>{
  if(b){const u=URL.createObjectURL(b);img.onload=()=>{URL.revokeObjectURL(u);setTimeout(next,60)};img.src=u}
  else setTimeout(next,500)}).catch(()=>setTimeout(next,1000))}
// Moves with unchanged buttons coalesce; button changes are never dropped.
function send(x,y,b){const l=q[q.length-1];if(l&&l.b==b)q.pop();q.push({x,y,b});if(!busy)flush()}
function flush(){if(!q.length)return;const p=q.shift();busy=true;
  fetch('/mouse',{method:'POST',body:JSON.stringify(p)}).finally(()=>{busy=false;flush()})}
function at(e){const r=img.getBoundingClientRect();return[(e.clientX-r.left)*%d/r.width,(e.clientY-r.top)*%d/r.height]}
img.addEventListener('mousemove',e=>{const[x,y]=at(e);send(x,y,buttons)});
img.addEventListener('mousedown',e=>{e.preventDefault();buttons|=e.button==2?2:e.button==1?4:1;const[x,y]=at(e);send(x,y,buttons)});
img.addEventListener('mouseup',e=>{buttons&=~(e.button==2?2:e.button==1?4:1);const[x,y]=at(e);send(x,y,buttons)});
img.addEventListener('contextmenu',e=>e.preventDefault());
document.getElementById('cmd').addEventListener('keydown',e=>{if(e.key!='Enter')return;
  fetch('/monitor',{method:'POST',body:e.target.value}).then(r=>r.text()).then(t=>document.getElementById('out').textContent=t);e.target.value=''});
next();
</script></body></html>""" % (W, W, W, H, W, H)


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def reply(self, code, body, ctype):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if self.path == "/":
            return self.reply(200, PAGE.encode(), "text/html; charset=utf-8")
        if self.path.startswith("/fb.png"):
            png = frame_png()
            if png is None:
                return self.reply(503, b"no scanout yet", "text/plain")
            return self.reply(200, png, "image/png")
        self.reply(404, b"", "text/plain")

    def do_POST(self):
        body = self.rfile.read(int(self.headers.get("Content-Length", 0)))
        if self.path == "/mouse":
            ev = json.loads(body)
            move_to(ev["x"], ev["y"])
            if int(ev["b"]) != last_b[0]:
                last_b[0] = int(ev["b"])
                mon.cmd(f"mouse_button {last_b[0]}")
            return self.reply(204, b"", "text/plain")
        if self.path == "/monitor":
            return self.reply(200, mon.cmd(body.decode()).encode(), "text/plain; charset=utf-8")
        self.reply(404, b"", "text/plain")


print(f"qemu-fbview: monitor {args.monitor}, open http://localhost:{args.port}")
ThreadingHTTPServer(("127.0.0.1", args.port), Handler).serve_forever()
