import os, sys; sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from common import S
s=S(1760,1200)
s.text(880,34,'Tiny210 显示相关硬件连接：Cortex-A8（ARM32）、VIC/IRQ、FIMD 及其 DMA、CMU、GPIO、LCD、I2C、USB 输入',22,'middle','600')
s.text(880,58,'实板地址（DRAM 从 0x20000000 开始）。实线 = 本移植在用；虚线 = 硬件有，本移植没用或没核实。橙色 = 中断，蓝色 = 总线访问/DMA，紫色 = 显示信号。',13,'middle',fill='#555')
# SoC
s.rect(20,80,1280,700,'#fafbfd','#444',rx=12,sw=1.8); s.text(36,102,'S5PV210 SoC',16,weight='600')
s.box(50,115,290,150,'Cortex-A8 CPU（ARMv7-A，单核）',['xv6 ARM32 内核，SVC/IRQ 模式','MMU：1 MiB section + 4 KiB L2 页','帧缓冲区映射为 Normal non-cacheable','IRQ 向量 vectors.S → arch_handle_irq()','CPU 自己写像素（无 GPU/2D 引擎）'],'#fff','#2160a0',tfill='#2160a0')
s.box(50,300,290,190,'VIC0..3（PL192）0xF2000000',['4 × 32 路，展平成 IRQ 0..127','IRQ 25 = VIC0 bit 25：PWM timer4','IRQ 55 = VIC1 bit 23：USB EHCI','IRQ 65 = VIC2 bit 1：LCD VSYNC','（帧中断，FIMD → VIC2）','irq-vic.c：request_irq / generic_handle_irq'],'#fff','#d35400',tfill='#d35400')
# FIMD with sub blocks
s.rect(380,115,420,375,'#fdf6ee','#d35400',rx=8,sw=1.6); s.text(392,137,'FIMD 显示控制器 0xF8000000',14,weight='600',fill='#d35400')
sub=[(392,150,190,62,'Window 0 DMA',['总线主控读 slot 0/1','ADD0B0/ADD1B0/ADD2'],False),
     (596,150,192,62,'Window 4 DMA',['读光标缓冲（ARGB）','VIDOSD4A/B 位置'],False),
     (392,222,396,40,'Window 1–3 DMA（空闲）',[],True),
     (392,272,396,58,'混合器（alpha / 色键）',['window 4 逐像素 alpha 叠在 window 0 上（BLD_PIX, BLENDCON）'],False),
     (392,340,190,74,'时序发生器',['VIDTCON0..2','VCLK = HCLK/(CLKVAL+1)','HSYNC VSYNC VDEN'],False),
     (596,340,192,74,'中断发生器',['VIDINTCON0/1','INTFRMEN + VSYNC','INTFRMPND'],False),
     (392,424,396,56,'影子寄存器 / SHADOWCON 0x034',['地址和窗口寄存器 VSYNC 锁存；bit 0/4 通道使能；bit 14 保护 window 4'],False)]
for x,y,w,h,t,b,d in sub: s.box(x,y,w,h,t,b,'#fff','#999' if d else '#d35400',d,tsize=12,bsize=11,tfill='#777' if d else '#b34700')
# right column
s.box(840,115,200,100,'CMU 时钟',['HCLK_DSYS 166.75 MHz','CLK_GATE_IP1 bit 0：FIMD','CLK_GATE_IP1 bit 17：EHCI'],'#fff','#2e8b57',tfill='#2e8b57')
s.box(840,240,200,80,'SYSCON',['DISPLAY_CONTROL','0xE0107008[1:0] = 2','FIMD → RGB 引脚'],'#fff','#a93d8c',tfill='#a93d8c')
s.box(840,345,200,130,'GPIO：GPF0..GPF3',['function 2 = LCD，PUD 关','GPF0[0..3] HSYNC VSYNC','       VDEN VCLK','GPF0[7:4] GPF1 GPF2','GPF3[3:0] → VD[23:0]'],'#fff','#a93d8c',tfill='#a93d8c')
s.box(1070,115,210,110,'DMC0（DDR2 控制器）',['总线从设备','CPU、FIMD、EHCI','都经它访问内存'],'#fff','#2160a0',tfill='#2160a0')
# bottom row
s.box(50,615,220,120,'PWM 定时器',['timer4：100 Hz tick（IRQ 25）','  → vblank 定时器模拟','timer3：时钟源 /16','  → clock_us、vblank 时间戳'],'#fff','#2e8b57',tfill='#2e8b57')
s.box(290,615,220,120,'PDMA0/1、MDMA（PL330）',['通用 DMA 控制器','显示不用：FIMD 自带','总线主控 DMA'],'#fff','#999',True,tfill='#777')
s.box(530,615,240,120,'I2C0..2',['本移植没有 I2C 驱动','触摸屏 / 面板控制若走 I2C','（取决于 LCD 模组，未核实）'],'#fff','#999',True,tfill='#777')
s.box(790,615,250,120,'USB EHCI 0xEC200000',['IRQ 55；周期调度轮询中断端点','只在启动时枚举（无热插拔）','低/全速设备需经高速 hub','每个 HID 接口一个 usb_device'],'#fff','#2160a0',tfill='#2160a0')
# bus bar
s.rect(40,535,1250,34,'#e8eef6','#2160a0',rx=4); s.text(665,557,'AXI / AHB / APB 总线矩阵（CPU 和各总线主控 ↔ DMC、外设寄存器）',12.5,'middle',fill='#2160a0',weight='600')
# off-chip
s.rect(1320,80,425,700,'#f7f7f7','#777',rx=12,sw=1.4); s.text(1336,102,'板上 / 片外',16,weight='600',fill='#444')
s.box(1335,115,395,210,'DDR2（DRAM 0x20000000 起）',['0x20008000 内核','0x27000000 win32k surface arena 16 MiB（不可缓存，D-cache 关）','0x28000000 帧缓冲保留区 4 MiB（不可缓存）','  +0       slot 0（fbcon，/dev/fb0）','  +2 MiB   slot 1（KMS 第二扫描槽）','  +0x377000 光标缓冲 72×64×4','EHCI 的 qTD/QH 和收发缓冲也在 DRAM'],'#fff','#2160a0',tfill='#2160a0')
s.box(1335,345,395,250,'LCD 模组（默认 S70，800×480）',['RGB 24 位并口：VD[23:0]','HSYNC、VSYNC、VDEN（DE）、VCLK 27.79 MHz','极性按面板表（VCLK 反相）','约 57 Hz（实测 vblank 16865 us）'],'#fff','#a93d8c',tfill='#a93d8c')
s.box(1350,480,175,100,'背光',['由底板/模组控制','内核没有驱动','（PWM 或一线，未核实）'],'#fff','#999',True,tsize=12,bsize=11,tfill='#777')
s.box(1540,480,175,100,'触摸屏',['未接（无 EV_ABS）','接口可能是 I2C','或一线，未核实'],'#fff','#999',True,tsize=12,bsize=11,tfill='#777')
s.box(1335,615,395,120,'USB hub → 罗技 Unifying 接收器 46d:c534',['全速设备，经 hub 走 split 事务','接口 0 = 键盘（usbkbd）','接口 1 = 鼠标（usbmouse）→ win32k 光标'],'#fff','#2160a0',tfill='#2160a0')
# arrows: bus
s.arrow([(50,190),(32,190),(32,552),(40,552)],'b',both=True)
s.text(36,515,'',10)
s.arrow([(500,490),(500,535)],'b',label='DMA 读帧',lx=506,ly=518,anchor='start')
s.arrow([(700,535),(700,490)],'b',label='CPU 写寄存器',lx=706,ly=518,anchor='start')
s.arrow([(1175,535),(1175,225)],'b',both=True)
s.arrow([(1280,170),(1335,170)],'b',both=True)
s.arrow([(160,569),(160,615)],'b',both=True)
s.arrow([(400,569),(400,615)],'k',dash=True,both=True)
s.arrow([(650,569),(650,615)],'k',dash=True,both=True)
s.arrow([(915,569),(915,615)],'b',both=True,label='qTD DMA',lx=921,ly=600,anchor='start')
# irq
s.arrow([(380,395),(340,395)],'o',label='IRQ 65',lx=360,ly=387,lsize=11)
s.arrow([(195,300),(195,265)],'o',label='nIRQ',lx=201,ly=288,anchor='start')
s.arrow([(110,615),(110,490)],'o',label='IRQ 25',lx=116,ly=600,anchor='start')
s.arrow([(1000,615),(1000,590),(280,590),(280,490)],'o',label='IRQ 55',lx=286,ly=585,anchor='start')
# clocks & display signals
s.arrow([(840,165),(800,165)],'g',label='时钟',lx=820,ly=157,lsize=10.5)
s.arrow([(800,450),(820,450),(820,280),(840,280)],'p')
s.arrow([(940,320),(940,345)],'p')
s.arrow([(1040,410),(1335,410)],'p',label='VD[23:0] HSYNC VSYNC VDEN VCLK',lx=1188,ly=402,lsize=11)
s.arrow([(1040,675),(1335,675)],'b',both=True,label='USB 2.0（hub 端口）',lx=1188,ly=667,lsize=11)
s.arrow([(650,735),(650,760),(1628,760),(1628,580)],'k',dash=True,label='（可能的触摸 I2C，未接）',lx=1140,ly=754,lsize=10.5)
# software band
y=805
s.rect(20,y,1725,375,'#fbfbfb','#999',rx=12); s.text(36,y+26,'对应的 ARM32 内核软件（谁驱动哪块硬件、向上提供什么）',15,weight='600')
sw=[('irq-vic.c','VIC0..3',['展平 128 路 IRQ','request_irq(65, fimd_irq)'],'#d35400'),
    ('samsung_pwm_timer.c\ntime.c','PWM timer3/4',['100 Hz tick → workqueue、','drm_vblank_timer_tick()'],'#2e8b57'),
    ('s3c-fb.c','FIMD 初始化、GPIO、CMU',['probe 一次写时序和 window 0','/dev/fb0、fbcon、s3c_fb_set_scanout'],'#d35400'),
    ('exynos_drm_fimd.c','FIMD 翻页/中断/window 4',['set_scanout、fimd_irq','cursor_set / cursor_move'],'#d35400'),
    ('drm_drv.c\ndrm_simple_kms.c','（纯软件）',['/dev/dri/card0：GEM、FB、','CRTC、master、vblank、drm_client'],'#2160a0'),
    ('ehci-hcd.c\nusbkbd.c / usbmouse.c','EHCI + HID',['input_report_rel/key','→ input core → win32k'],'#2160a0'),
    ('win32k.c','（内核客户端）',['合成 → drm_client_flip','鼠标 → drm_client_cursor_move'],'#a93d8c')]
bw=232; gap=10
for i,(f,hw,b,c) in enumerate(sw):
    x=36+i*(bw+gap)
    s.rect(x,y+45,bw,150,'#fff',c)
    fl=f.split('\n')
    for k,l in enumerate(fl): s.text(x+10,y+67+k*16,l,12.5,weight='600',fill=c,mono=True)
    yy=y+67+len(fl)*16+4
    s.text(x+10,yy,'硬件：'+hw,11.5,fill='#444')
    s.lines(x+10,yy+20,b,11.5,fill='#333')
s.lines(36,y+225,['一帧画面怎么到屏幕：win32k（或 drmtest）用 CPU 把像素写进 DDR 里不在屏上的 slot → exynos_drm_fimd 把 slot 地址写进 FIMD 的影子寄存器 →',
 'VSYNC 时锁存，Window 0 DMA 经总线和 DMC 从 DDR 读这一帧 → 混合器叠上 window 4 光标 → 时序发生器按 VCLK 输出 → DISPLAY_CONTROL、GPF0..3 → 面板。',
 '同时 FIMD 的中断发生器发 VSYNC 帧中断 → VIC2 bit 1 → CPU IRQ → fimd_irq → drm_simple_handle_vblank 唤醒等待翻页的人。',
 '鼠标怎么变成光标：接收器 → hub → EHCI 周期调度（DMA 写报告进 DDR）→ IRQ 55 → usbmouse → input core → win32k → fimd_cursor_move 改 VIDOSD4A/B。',
 '没有用到：通用 DMA（PL330）、I2C、背光控制、FIMD window 1–3；它们在图里画成虚线。'],13,dy=25,fill='#333')
open(sys.argv[1],'w').write(s.svg())
