FONT="'PingFang SC','Noto Sans CJK SC','Helvetica Neue',Arial,sans-serif"
COL={'k':'#555','o':'#d35400','b':'#2160a0','p':'#a93d8c','g':'#2e8b57','r':'#c0392b'}
def esc(t): return t.replace('&','&amp;').replace('<','&lt;').replace('>','&gt;')
class S:
    def __init__(s,w,h): s.w,s.h,s.o=w,h,[]
    def add(s,x): s.o.append(x)
    def rect(s,x,y,w,h,fill='#fff',stroke='#888',dash=False,rx=6,sw=1.2):
        s.add(f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="{rx}" fill="{fill}" stroke="{stroke}" stroke-width="{sw}"{" stroke-dasharray=\"6 4\"" if dash else ""}/>')
    def text(s,x,y,t,size=12,anchor='start',weight=None,fill='#222',mono=False):
        f=' font-family="Menlo,Consolas,monospace"' if mono else ''
        wt=f' font-weight="{weight}"' if weight else ''
        s.add(f'<text x="{x}" y="{y}" text-anchor="{anchor}" font-size="{size}"{wt} fill="{fill}"{f}>{esc(t)}</text>')
    def lines(s,x,y,ts,size=12,dy=None,**k):
        dy=dy or size+5
        for i,t in enumerate(ts):
            mono=t.startswith('`'); t=t.strip('`')
            s.text(x,y+i*dy,t,size,mono=mono,**k)
    def box(s,x,y,w,h,title,body=(),fill='#fff',stroke='#888',dash=False,tsize=13,bsize=11.5,tfill='#222'):
        s.rect(x,y,w,h,fill,stroke,dash)
        s.text(x+10,y+20,title,tsize,weight='600',fill=tfill)
        s.lines(x+10,y+38,list(body),bsize,fill='#333')
    def arrow(s,pts,c='k',label=None,lx=None,ly=None,dash=False,sw=1.6,anchor='middle',lsize=11,both=False):
        d='M'+' L'.join(f'{x},{y}' for x,y in pts)
        m={'k':'ar','o':'arO','b':'arB','p':'arP','g':'arG','r':'arR'}[c]
        st=f' marker-start="url(#{m})"' if both else ''
        s.add(f'<path d="{d}" fill="none" stroke="{COL[c]}" stroke-width="{sw}"{" stroke-dasharray=\"6 4\"" if dash else ""} marker-end="url(#{m})"{st}/>')
        if label:
            if lx is None:
                (x1,y1),(x2,y2)=pts[0],pts[1]; lx,ly=(x1+x2)/2,(y1+y2)/2-5
            for i,l in enumerate(label.split('\n')):
                s.text(lx,ly+i*(lsize+3),l,lsize,anchor,fill=COL[c])
    def svg(s):
        mk=''.join(f'<marker id="{i}" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse"><path d="M0,0 L10,5 L0,10 z" fill="{COL[c]}"/></marker>' for c,i in [('k','ar'),('o','arO'),('b','arB'),('p','arP'),('g','arG'),('r','arR')])
        return (f'<svg xmlns="http://www.w3.org/2000/svg" width="{s.w}" height="{s.h}" viewBox="0 0 {s.w} {s.h}" font-family="{FONT}" font-size="12">\n<defs>{mk}</defs>\n<rect width="{s.w}" height="{s.h}" fill="#ffffff"/>\n'+'\n'.join(s.o)+'\n</svg>\n')
