import os, sys; sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from common import S
s=S(1720,1215)
s.text(860,34,'S5PV210 FIMD 的硬件功能如何为 KMS 服务（/dev/dri/card0 → exynos_drm_fimd.c → FIMD 寄存器）',22,'middle','600')
s.text(860,58,'左：DRM/KMS 的软件对象和 ioctl；中：exynos_drm_fimd.c / s3c-fb.c 里把它们落到硬件的函数；右：FIMD 内部功能块和寄存器。虚线 = 硬件有、KMS 没用。实板地址。',13,'middle',fill='#555')
# containers
s.rect(20,80,520,800,'#f4f8fc','#2160a0',rx=10,sw=1.6); s.text(36,104,'DRM/KMS（软件，drm_simple_kms.c）',15,weight='600',fill='#2160a0')
s.rect(960,80,500,800,'#fdf6ee','#d35400',rx=10,sw=1.6); s.text(976,104,'FIMD 0xF8000000（硬件，显示控制器）',15,weight='600',fill='#d35400')
s.rect(1490,80,210,800,'#f6f6f6','#777',rx=10,sw=1.4); s.text(1505,104,'DDR2（不可缓存保留区）',14,weight='600',fill='#444')
rows=[118,223,328,433,538,643,748]; H=95
L=[('扫描缓冲：GEM dumb ×2 + FB',['CREATE_DUMB / MAP_DUMB / ADDFB / mmap','handle 1,2 → fb 256,257；800×480 XRGB8888，','pitch 3200；用户用 1 MiB section 映射']),
   ('提交：PAGE_FLIP / SETCRTC',['commit_locked(slot) = set_scanout + vblank_wait','同一时刻只有一个 master（用户或 win32k）','关闭 card0 → 切回 slot 0（fbcon）']),
   ('vblank：WAIT_VBLANK、flip.sequence',['vbl_count、vbl_waiters、10 tick 超时','中断 3 帧不来 → 改用 100 Hz 定时器模拟','（QEMU 替身没有中断，一直用定时器）']),
   ('CRTC 1 + 模式',['GETCRTC / GETCONNECTOR 报告唯一模式','800x480，clock 27791 kHz，57 Hz','h 800/880/890/926  v 480/502/510/525']),
   ('Encoder 3 + Connector 2（DPI，type 17）',['固定连接、永远 connected','SETCRTC 只接受这一个模式','（不做真正的 modeset，时序由 s3c-fb 定）']),
   ('光标平面（内核客户端用）',['drm_client_cursor_set / cursor_move','win32k：12×19 箭头，鼠标移动只改位置','release / 新 master 时隐藏']),
   ('Overlay 平面',['drm_client_overlay_* 返回 -1','win32k 的 W32_OVERLAY 总是"自己画"','（camview 视频平面在 tiny210 上没有）'])]
R=[('Window 0 DMA（总线主控）',['VIDW00ADD0B0 0x0A0 起始地址','VIDW00ADD1B0 0x0D0 结束地址','VIDW00ADD2 0x100 PAGEWIDTH 3200，OFFSIZE 0']),
   ('影子寄存器 + SHADOWCON 0x034',['地址寄存器写入后先进"影子"，','下一个 VSYNC 才锁存成活动值 → 不撕裂','bit 0/4：window 0/4 通道；bit 10+n：保护']),
   ('中断发生器 VIDINTCON0/1',['0x130：INTEN | INTFRMEN | FRAMESEL0=VSYNC','0x134：INTFRMPND（bit 1，写 1 清除）','→ VIC2 bit 1 = IRQ 65（实板 16865 us 一帧）']),
   ('时序发生器 + 像素时钟',['VIDTCON0..2：vbp/vfp/vsw、hbp/hfp/hsw、尺寸','VIDCON0 CLKVAL=5：166.75 MHz/6 = 27.79 MHz','VIDCON1：VCLK/HSYNC/VSYNC/VDEN 极性']),
   ('RGB 并口输出',['24 位 VD[23:0] = R[23:16] G[15:8] B[7:0]','DISPLAY_CONTROL 0xE0107008 = 2 选 RGB','GPF0..GPF3 function 2 → LCD 座子']),
   ('Window 4 + 混合器',['WINCON4：BPP 0xD（A-R8G8B8）BLD_PIX ALPHA_SEL','VIDOSD4A/B 位置，VIDOSD4C alpha，BLENDCON','VIDW04ADD0B0/ADD1B0/ADD2：裁剪后的缓冲窗']),
   ('Window 1–3',['同样支持 ARGB 逐像素混合和色键','本移植没有使用','（将来可做 overlay 平面）'])]
for i,y in enumerate(rows):
    dash = i==6
    s.box(40,y,480,H-12,L[i][0],L[i][1],'#fff','#2160a0' if not dash else '#999',dash,tfill='#2160a0' if not dash else '#777')
    s.box(980,y,460,H-12,R[i][0],R[i][1],'#fff','#d35400' if not dash else '#999',dash,tfill='#d35400' if not dash else '#777')
mid=[('fimd_set_scanout(slot)\n→ s3c_fb_set_scanout(pa)','b',False),
     ('写 ADD0B0/ADD1B0 + SHADOWCON|=1\nvblank_wait() 睡到锁存后','b',False),
     ('fimd_irq(): 清 INTFRMPND\n→ drm_simple_handle_vblank()','o',True),
     ('fimd_fill_mode(): 从面板表\n和实际 VCLK 算出模式（只读）','o',True),
     ('connector_type = DPI\n（硬件固定，软件只描述）','o',True),
     ('fimd_cursor_set / fimd_cursor_move\nSHADOWCON 保护位包住一组写','b',False),
     ('（未连接）','k',False)]
for i,y in enumerate(rows):
    t,c,rev=mid[i]; cy=y+(H-12)/2
    if i==6:
        s.arrow([(520,cy),(980,cy)],'k',dash=True); s.text(750,cy-6,t,11,'middle',fill='#888'); continue
    pts=[(980,cy),(520,cy)] if rev else [(520,cy),(980,cy)]
    s.arrow(pts,c)
    for k,l in enumerate(t.split('\n')): s.text(750,cy-22+k*15,l,11.5,'middle',fill='#333',mono=k==0 and '(' in l)
# DDR boxes
s.box(1505,118,180,83,'slot 0',['0x28000000','1.5 MiB；fbcon / fb0'],'#fff','#777')
s.box(1505,213,180,83,'slot 1',['0x28200000','KMS 第二个扫描槽'],'#fff','#777')
s.box(1505,643,180,83,'光标缓冲',['0x28377000','72×64×4 B，左右 4 列透明'],'#fff','#777')
s.box(1505,320,180,300,'为什么按 1 MiB',['ARM32 用户 mmap 只映射','1 MiB section：槽起点','和长度都按 1 MiB 对齐','','4 MiB 保留区：','+0 slot0，+2 MiB slot1，','+3.5 MiB 后是光标缓冲'],'#fafafa','#bbb')
s.arrow([(1505,160),(1440,160)],'o')
s.arrow([(1505,255),(1470,255),(1470,175),(1440,175)],'o')
s.arrow([(1505,684),(1440,684)],'o')
s.text(1505,124-0,'',10)
s.text(1700-10,868,'橙色箭头 = FIMD 自己的 DMA 读取',10.5,'end',fill='#d35400')
# pipeline inside FIMD (right edge vertical flow hint)
s.text(1450,875,'',11)
# timeline
ty=905
s.rect(20,ty,1680,290,'#fbfbfb','#999',rx=10); s.text(36,ty+26,'一次翻页在硬件上的时间顺序（drm_client_flip / PAGE_FLIP）',15,weight='600')
steps=[('① 画后台缓冲','CPU 往不在屏上的 slot 1','写完整一帧（不可缓存，','直接到 DDR）'),
       ('② 写地址寄存器','set_scanout：ADD0B0 =','0x28200000，进影子寄存器','此刻屏上仍是 slot 0'),
       ('③ 扫描当前帧','FIMD 的 DMA 继续读','slot 0，时序发生器照常','输出到 VSYNC 前'),
       ('④ VSYNC','影子 → 活动寄存器；','INTFRMPND = 1；','下一帧开始读 slot 1'),
       ('⑤ IRQ 65','VIC2 → arm32 IRQ 向量 →','fimd_irq 清 pending →','vbl_count++，wakeup'),
       ('⑥ flip 返回','vblank_wait 醒来，返回','sequence；slot 0 现在','空闲，可以画下一帧')]
bw=255; gap=22; x0=36
for i,st in enumerate(steps):
    x=x0+i*(bw+gap); c='#d35400' if i in (2,3) else '#2160a0'
    s.box(x,ty+45,bw,110,st[0],st[1:],'#fff',c,tfill=c,bsize=12)
    if i<5: s.arrow([(x+bw,ty+100),(x+bw+gap,ty+100)],'k')
s.lines(36,ty+185,['蓝色 = 软件做的事，橙色 = FIMD 硬件自己做的事。KMS 不撕裂的关键是 ② 和 ④ 之间：地址寄存器有影子，只在 VSYNC 生效；',
 '帧中断告诉软件"已经换过去了"，旧缓冲这时才能重画。如果 ② 恰好落在 VSYNC 附近，可能晚一帧生效（drm-kms.md 4.5 节的锁存竞争）。',
 '光标同理：fimd_cursor_move 在 SHADOWCON bit 14 保护下写 VIDOSD4A/B 和 VIDW04ADD*，下一个 VSYNC 一起生效，不需要等待，也不碰像素。',
 'FIMD 没有、由软件补上的：对象/句柄/master 规则（drm_simple_kms.c）；中断失效时的定时器 vblank；模式只有面板这一个（不能真正 modeset）。'],13,dy=24,fill='#333')
open(sys.argv[1],'w').write(s.svg())
