"""Mercury Monitor — local, read-only, four-GPU floating panel."""
import sys
import json
import argparse
import os
import time
from collections import deque
from pathlib import Path

from PySide6.QtCore import Qt,QRectF,QPointF,QSettings,QTimer,QSize
from PySide6.QtGui import (QColor,QPen,QBrush,QFont,QFontMetricsF,QPainter,QPainterPath,
                            QLinearGradient,QIcon,QPixmap,QCursor,QActionGroup)
from PySide6.QtWidgets import QApplication,QWidget,QSystemTrayIcon,QMenu,QToolTip
from PySide6.QtNetwork import QLocalServer,QLocalSocket
from feed import Feed,ROOT

BG="#111827"
PANEL="#162032"
LINE="#273346"
TRACK="#364255"
MAIN="#f1f5f9"
MUTED="#a1b1c8"
SOFT="#8b9db7"
BLUE="#86c4ff"
GREEN="#25c569"
AMBER="#f6a415"
RED="#f35f68"
HEADER,ROW,FOOT=43,89,30
COMPACT=89
WIDTH=484
INTERVALS=(5,15,30,60,120)
MENU="""
QMenu { background:#172236; color:#edf2fa; border:1px solid #3b485f;
font: 13px 'Microsoft YaHei UI'; padding:5px; }
QMenu::item { padding:6px 23px 6px 24px; border-radius:4px; }
QMenu::item:selected { background:#2a405e; }
QMenu::item:disabled {color:#8496ae;}
QMenu::separator {height:1px;background:#334155;margin:4px;}
QToolTip {color:#f1f5f9;background:#1c293e;border:1px solid #43526b;
padding:5px;font:12px 'Microsoft YaHei UI';}
"""


def level(pct):
    if pct is None:return SOFT
    if pct>=90:return RED
    if pct>=70:return AMBER
    return GREEN


def value(n,suffix=""):
    return "—" if n is None else str(n)+suffix


def gib(n):
    return "—" if n is None else f"{n/1024:.1f}"


def owners(card):
    names=list(dict.fromkeys(p["user"] for p in card["procs"]))
    return ", ".join(names).replace("?", "未知") or "无计算进程"


def font(px=13,bold=False):
    f=QFont("Segoe UI")
    f.setFamilies(["Segoe UI","Microsoft YaHei UI"])
    f.setPixelSize(px)
    f.setWeight(QFont.DemiBold if bold else QFont.Normal)
    return f


def stroke(color,width=1.5):
    return QPen(QColor(color),width,Qt.SolidLine,Qt.RoundCap,Qt.RoundJoin)


def roundbox(p,r,color,radius=5,border=None):
    p.setBrush(QColor(color))
    p.setPen(stroke(border,1) if border else Qt.NoPen)
    p.drawRoundedRect(r,radius,radius)


def label(p,x,y,w,h,s,color=MAIN,size=13,bold=False,align=Qt.AlignLeft):
    if w<=0:return
    f=font(size,bold)
    p.setFont(f)
    p.setPen(QColor(color))
    text=QFontMetricsF(f).elidedText(str(s),Qt.ElideRight,w)
    p.drawText(QRectF(x,y,w,h),align|Qt.AlignVCenter,text)


def orb(p,x,y,d):
    p.save()
    p.translate(x,y)
    p.scale(d/32,d/32)
    p.setPen(Qt.NoPen)
    grad=QLinearGradient(3,1,28,31)
    grad.setColorAt(0,QColor("#a1e5fc"))
    grad.setColorAt(.45,QColor("#539bea"))
    grad.setColorAt(1,QColor("#5858ba"))
    p.setBrush(grad)
    p.drawEllipse(QRectF(5,5,22,22))
    p.setBrush(Qt.NoBrush)
    p.translate(16,16)
    p.rotate(-33)
    p.setPen(stroke("#142441",4.3))
    p.drawArc(QRectF(-17,-6,34,12),172*16,195*16)
    p.setPen(stroke("#afdfff",1.8))
    p.drawArc(QRectF(-17,-6,34,12),155*16,225*16)
    p.restore()


def icon():
    px=QPixmap(128,128)
    px.fill(Qt.transparent)
    p=QPainter(px)
    p.setRenderHint(QPainter.Antialiasing)
    roundbox(p,QRectF(0,0,128,128),BG,30)
    orb(p,8,8,112)
    p.end()
    return QIcon(px)


def glyph(p,key,x,y,color=MUTED):
    p.save()
    p.translate(x,y)
    p.setBrush(Qt.NoBrush)
    p.setPen(stroke(color,1.45))
    def line(x1,y1,x2,y2):
        p.drawLine(QPointF(x1,y1),QPointF(x2,y2))
    if key=="refresh":
        p.drawArc(QRectF(-6,-6,12,12),105*16,296*16)
        line(5,-7,5,-3)
        line(5,-3,1,-3)
    elif key in ("up","down","right"):
        p.rotate({"up":180,"down":0,"right":-90}[key])
        line(-4,-2,0,2)
        line(0,2,4,-2)
    elif key=="settings":
        p.drawEllipse(QRectF(-5.5,-5.5,11,11))
        p.drawEllipse(QRectF(-2,-2,4,4))
        for _ in range(8):
            line(0,-6,0,-7.6)
            p.rotate(45)
    elif key=="hide":
        line(-5,2,5,2)
    elif key=="quit":
        line(-4.7,-4.7,4.7,4.7)
        line(-4.7,4.7,4.7,-4.7)
    elif key=="user":
        p.drawEllipse(QRectF(-2.65,-5.7,5.3,5.3))
        p.drawArc(QRectF(-5,1.6,10,8),0,180*16)
    p.restore()


class Panel(QWidget):
    def __init__(self, feed, settings, preview=False):
        self.feed=feed
        self.config=settings
        self.preview=preview
        self.compact=settings.value("compact",False,type=bool)
        self.pinned=settings.value("topmost",True,type=bool)
        super().__init__(None,Qt.Tool|Qt.FramelessWindowHint|
                         (Qt.WindowStaysOnTopHint if self.pinned else Qt.Widget))
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setWindowTitle("Mercury Monitor")
        self.setWindowIcon(icon())
        self.setMouseTracking(True)
        self.opened=set()
        self.offset=0
        self.max_offset=0
        self.history=[deque(maxlen=40) for _ in range(4)]
        self.hover=""
        self.areas={}
        self.pressed=""
        self.drag=None
        self.resizing=False
        self.moved=False
        self.tray=None
        self.menu=None
        self.setMinimumWidth(414)
        self.setMaximumWidth(820)
        self.resize(settings.value("width",WIDTH,type=int),HEADER+4*ROW+FOOT)
        screen=QApplication.primaryScreen().availableGeometry()
        pos=settings.value("position")
        if pos and any(s.availableGeometry().contains(pos) for s in QApplication.screens()):
            self.move(pos)
        else:
            self.move(screen.right()-self.width()-20,screen.top()+36)
        self.fit()
        feed.changed.connect(self.on_change)
        feed.sample.connect(self.new_data)
        if not preview and QSystemTrayIcon.isSystemTrayAvailable():
            self.tray=QSystemTrayIcon(self.windowIcon(),self)
            self.tray.setToolTip("Mercury Monitor")
            self.tray.activated.connect(self.tray_clicked)
            self.tray.setContextMenu(self.options())
            self.tray.show()

    def new_data(self,cards):
        for c in cards:
            self.history[c["index"]].append(c["usage"])
        self.fit()
        self.update()

    def fit(self):
        screen=self.screen().availableGeometry()
        body=ROW*4+sum(self.extra(c) for c in self.feed.cards)
        h=COMPACT if self.compact else min(HEADER+body+FOOT,screen.height()-24)
        self.max_offset=0 if self.compact else max(0,body-(h-HEADER-FOOT))
        self.offset=min(self.offset,self.max_offset)
        self.resize(self.width(),h)
        self.move(max(screen.left(),min(self.x(),screen.right()-self.width()+1)),
                  max(screen.top(),min(self.y(),screen.bottom()-self.height()+1)))

    def extra(self,c):
        return (32+max(1,len(c["procs"]))*23) if c["index"] in self.opened else 0

    def on_change(self):
        if self.tray:
            summary="Mercury Monitor · "+self.state_text()
            if self.feed.cards:
                summary+="\n"+"\n".join(f"GPU {c['index']}   {value(c['usage'],'%')}   {owners(c)}" for c in self.feed.cards)
            self.tray.setToolTip(summary[:125])
        self.update()

    def state_text(self):
        f=self.feed
        if f.pending and not f.cards:return "连接 局域网主机…" if hasattr(f,"host") else "连接 Mercury…"
        if getattr(getattr(f,"publisher",None),"error",False):return "局域网快照写入失败"
        if f.problem:
            return "连接暂停" if f.hold else "连接中断"
        if f.stale():return "数据过期"
        return "局域网主机 已连接" if hasattr(f,"host") else "已连接"

    def change_interval(self,sec):
        self.feed.interval=sec
        self.feed.due=time.monotonic()+sec
        self.config.setValue("interval",sec)

    def connection_settings(self):
        from ssh_dialog import ConnectionDialog
        f=self.feed
        dialog=ConnectionDialog(self, bool(getattr(f,"publisher",None)))
        try:
            if not dialog.exec():
                return
        finally:
            dialog.deleteLater()
        if getattr(f,"publisher",None):
            f.publisher.flush(True)
            f.publisher.at=None
            f.publisher.prev=None
        f.close()
        f.closed=f.pending=f.hold=False
        f.cards=[]
        f.received=None
        f.problem=""
        f.failures=0
        for line in self.history:
            line.clear()
        f.start()

    def options(self):
        m=QMenu(self)
        m.addAction("显示悬浮窗",self.reveal)
        m.addAction("立即刷新",lambda:self.feed.poll(True))
        if not hasattr(self.feed,"host") and not getattr(sys,"frozen",False):
            m.addAction("SSH 连接与跳板机…",self.connection_settings)
        self.mode_action=m.addAction("紧凑模式")
        self.mode_action.setCheckable(True)
        self.mode_action.setChecked(self.compact)
        self.mode_action.triggered.connect(self.toggle)
        self.pin_action=m.addAction("始终置顶")
        self.pin_action.setCheckable(True)
        self.pin_action.setChecked(self.pinned)
        self.pin_action.triggered.connect(self.pin)
        sub=m.addMenu("刷新间隔")
        group=QActionGroup(sub)
        for sec in INTERVALS:
            a=sub.addAction(f"{sec} 秒")
            a.setCheckable(True)
            a.setChecked(sec==self.feed.interval)
            group.addAction(a)
            a.triggered.connect(lambda _,s=sec:self.change_interval(s))
        m.addSeparator()
        m.addAction("展开全部进程",lambda:self.set_all(True))
        m.addAction("收起全部进程",lambda:self.set_all(False))
        m.addSeparator()
        m.addAction("退出 Mercury Monitor",self.quit)
        self.menu=m
        return m

    def reveal(self):
        self.showNormal()
        self.fit()
        self.raise_()
        self.activateWindow()

    def tray_clicked(self,reason):
        if reason in (QSystemTrayIcon.Trigger,QSystemTrayIcon.DoubleClick):
            self.reveal()

    def toggle(self):
        self.compact=not self.compact
        self.offset=0
        self.config.setValue("compact",self.compact)
        if self.menu:self.mode_action.setChecked(self.compact)
        self.fit()
        self.update()

    def pin(self):
        self.pinned=not self.pinned
        self.config.setValue("topmost",self.pinned)
        self.setWindowFlag(Qt.WindowStaysOnTopHint,self.pinned)
        self.reveal()

    def set_all(self,expand):
        if self.compact:self.toggle()
        self.opened=set(range(4)) if expand else set()
        self.offset=0
        self.reveal()
        self.update()

    def popup(self,pos):
        (self.menu or self.options()).popup(pos)

    def quit(self):
        self.save_position()
        QApplication.quit()

    def save_position(self):
        self.config.setValue("position",self.pos())
        self.config.setValue("width",self.width())
        self.config.sync()

    def closeEvent(self,event):
        event.accept()
        self.quit()

    def mark(self,key,r,tip=""):
        self.areas[key]=(r,tip)

    def hit(self,pos):
        for key,(r,_) in self.areas.items():
            if r.contains(pos):return key
        return ""

    def wheelEvent(self,event):
        if self.max_offset:
            self.offset=min(self.max_offset,max(0,self.offset-int(event.angleDelta().y()*.55)))
            self.update()

    def mousePressEvent(self,e):
        if e.button()==Qt.RightButton:
            self.popup(e.globalPosition().toPoint())
            return
        if e.button()!=Qt.LeftButton:return
        self.pressed=self.hit(e.position())
        self.drag=e.globalPosition().toPoint()-self.pos()
        self.moved=False
        self.resizing=self.pressed=="resize"

    def mouseMoveEvent(self,e):
        if self.drag is not None:
            if self.resizing:
                self.resize(int(e.globalPosition().x()-self.x()),self.height())
                self.moved=True
            elif self.moved or (e.globalPosition().toPoint()-self.pos()-self.drag).manhattanLength()>4:
                self.moved=True
                self.move(e.globalPosition().toPoint()-self.drag)
            return
        key=self.hit(e.position())
        if key!=self.hover:
            self.hover=key
            self.setCursor(Qt.SizeHorCursor if key=="resize" else Qt.PointingHandCursor if key else Qt.ArrowCursor)
            self.setToolTip(self.areas.get(key,(None,""))[1])
            self.update()

    def leaveEvent(self,e):
        self.hover=""
        self.update()

    def mouseReleaseEvent(self,e):
        if e.button()!=Qt.LeftButton:return
        key=self.hit(e.position())
        self.drag=None
        self.resizing=False
        if self.moved:
            self.fit()
            self.save_position()
            return
        if key!=self.pressed:return
        if key=="refresh":self.feed.poll(True)
        elif key=="fold":self.toggle()
        elif key=="settings":self.popup(e.globalPosition().toPoint())
        elif key=="hide":
            if self.tray:self.hide()
            else:self.showMinimized()
        elif key=="quit":self.quit()
        elif key.startswith("gpu"):
            if self.compact:self.toggle()
            self.opened.symmetric_difference_update({int(key[-1])})
            self.fit()
            self.update()
        self.hover=""

    def keyPressEvent(self,event):
        if event.key()==Qt.Key_Escape and self.tray:self.hide()
        elif event.key()==Qt.Key_F5:self.feed.poll(True)
        elif event.key()==Qt.Key_Space:self.toggle()


    def title(self,p,w):
        f=self.feed
        orb(p,12,9,25)
        label(p,45,0,151,HEADER,"Mercury Monitor",MAIN,15,True)
        if self.compact:
            text="更新中" if f.pending else self.state_text() if f.stale() else self.age_text()
            col=AMBER if f.stale() else MUTED
        else:
            models={c["name"].removeprefix("NVIDIA ") for c in f.cards}
            text=("4 × "+next(iter(models))) if len(models)==1 else "4 GPUs"
            col=MUTED
        if w<439 and not self.compact:
            text="4 GPUs"
        label(p,181,1,w-342,HEADER,text,col,12)
        items=[("refresh","refresh","立即刷新  F5"),("fold","up" if self.compact else "down","切换紧凑模式  Space"),
               ("settings","settings","设置"),("hide","hide","最小化到托盘"),("quit","quit","退出")]
        for i,(key,symbol,tip) in enumerate(items):
            x=w-146+i*31
            r=QRectF(x-14,7,28,28)
            self.mark(key,r,tip)
            if key==self.hover:roundbox(p,r,"#8b3244" if key=="quit" else LINE,6)
            glyph(p,symbol,x,21,BLUE if key=="refresh" and f.pending else MAIN if self.hover==key else MUTED)
        p.setPen(stroke(LINE,1))
        p.drawLine(1,HEADER-1,w-2,HEADER-1)

    def age_text(self):
        n=self.feed.age()
        if n is None:return "等待首次采样"
        if n<2:return "刚刚更新"
        return f"{n} 秒前" if n<60 else f"{n//60} 分钟前"

    def footer(self,p,w,y):
        f=self.feed
        roundbox(p,QRectF(1,y,w-2,1),LINE,0)
        dot=RED if f.hold else AMBER if f.stale() else GREEN
        roundbox(p,QRectF(14,y+12,7,7),dot,3.5)
        status=self.state_text()
        right=f"{f.interval} 秒刷新"
        if f.problem:
            status=f.problem+("  ·  上次采样 "+str(f.age())+" 秒前" if f.cards else "  ·  暂无数据")
            right="点刷新重试" if f.hold else f"{max(0,int(f.due-time.monotonic()))} 秒后重试"
        elif f.cards:
            status+=("  ·  "+self.age_text()) if not f.pending else "  ·  正在更新…"
            right=time.strftime("%H:%M:%S",time.localtime(time.time()-f.age()))+f"   /   {f.interval}s"
        label(p,28,y,w-165,FOOT,status,AMBER if f.stale() else MUTED,12)
        label(p,w-143,y,117,FOOT,right,SOFT,12,False,Qt.AlignRight)

    def spark(self,p,idx,x,y):
        history=self.history[idx]
        if len(history)<4:return
        p.save()
        prev=None
        for n,v in enumerate(history):
            if v is None:
                prev=None
                continue
            xy=QPointF(x-(len(history)-1-n)*82/(len(history)-1),y+15-v*.15)
            if prev:
                p.setPen(stroke("#7798c8",1.45))
                p.drawLine(prev,xy)
            prev=xy
        p.restore()

    def bar(self,p,y,w,title,pct,stat):
        x=65
        width=w-x-179
        label(p,17,y,47,22,title,MUTED,13)
        roundbox(p,QRectF(x,y+6,width,10),TRACK,4)
        if pct is not None and pct>0:
            filled=min(width,max(2,width*pct/100))
            roundbox(p,QRectF(x,y+6,filled,10),level(pct),min(4,filled/2))
        label(p,w-174,y,45,22,value(pct,"%"),MAIN,14,True,Qt.AlignRight)
        label(p,w-125,y,109,22,stat,MUTED,12,False,Qt.AlignRight)

    def gpu(self,p,w,y,card,idx):
        is_open=idx in self.opened
        key="gpu"+str(idx)
        procs=card["procs"] if card else []
        name=owners(card) if card else "—"
        r=QRectF(6,y+3,w-12,ROW-6)
        hit=r.intersected(QRectF(1,HEADER,w-2,self.height()-FOOT-HEADER))
        if not hit.isEmpty():
            tip="点击展开或收起进程列表"
            if card:
                tip=f"{card['name']}  ·  {name}\n显存 {value(card['used'])} / {value(card['total'])} MiB\n"+tip
            self.mark(key,hit,tip)
        if key==self.hover:
            roundbox(p,r,PANEL,7)
        glyph(p,"down" if is_open else "right",20,y+18,BLUE if key==self.hover else MUTED)
        label(p,34,y+4,59,28,f"GPU {idx}",MAIN,15,True)
        glyph(p,"user",104,y+18,BLUE if procs else SOFT)
        label(p,117,y+4,w-307,28,name,BLUE if procs else SOFT,13,True)
        self.spark(p,idx,w-98,y+11)
        label(p,w-93,y+4,77,28,f"{len(procs)} 个进程" if card else "—",SOFT,12,False,Qt.AlignRight)
        usage=card["usage"] if card else None
        mem=round(100*card["used"]/card["total"]) if card and card["total"] and card["used"] is not None else None
        power=(value(card["temp"],"°C")+"  ·  "+value(card["watts"]," W")) if card else "—"
        memory=gib(card["used"])+" / "+gib(card["total"])+" GiB" if card else "—"
        self.bar(p,y+34,w,"GPU",usage,power)
        self.bar(p,y+58,w,"VRAM",mem,memory)
        end=y+ROW
        if card and is_open:
            height=self.extra(card)
            roundbox(p,QRectF(14,end-2,w-28,height-4),"#0c1321",6)
            columns=[(25,104,"用户"),(134,80,"PID"),(220,w-349,"进程"),(w-124,96,"显存")]
            for x,width,text in columns:
                label(p,x,end,width,22,text,SOFT,11,False,Qt.AlignRight if text=="显存" else Qt.AlignLeft)
            if not procs:label(p,25,end+22,w-60,23,"未发现计算进程",MUTED,12)
            for j,proc in enumerate(procs):
                values=[proc["user"],proc["pid"],proc["app"],gib(proc["used"])+" GiB"]
                for i,(x,width,_) in enumerate(columns):
                    label(p,x,end+22+j*23,width,23,values[i],BLUE if i==0 else MAIN,12,False,
                          Qt.AlignRight if i==3 else Qt.AlignLeft)
            end+=height
        if idx<3:roundbox(p,QRectF(15,end-1,w-30,1),LINE,0)
        return end

    def pills(self,p,w):
        gap=7
        width=(w-26-3*gap)/4
        for idx in range(4):
            c=self.feed.cards[idx] if self.feed.cards else None
            v=c["usage"] if c else None
            x=13+(width+gap)*idx
            r=QRectF(x,51,width,28)
            name="gpu"+str(idx)
            tip=self.state_text()
            if c:
                tip+=f"\nGPU {idx} · {owners(c)}\n{gib(c['used'])} / {gib(c['total'])} GiB"
            self.mark(name,r,tip)
            roundbox(p,r,"#202c40",14,BLUE if self.hover==name else "#38475f")
            clip=QPainterPath()
            clip.addRoundedRect(r.adjusted(1,1,-1,-1),13,13)
            p.save()
            p.setClipPath(clip)
            fill=QColor(level(v))
            fill.setAlpha(140)
            p.fillRect(QRectF(x,51,width*(v or 0)/100,28),fill)
            p.restore()
            label(p,x,51,width,28,f"GPU {idx}  "+value(v,"%"),MAIN,13,True,Qt.AlignCenter)

    def paintEvent(self,event):
        self.areas={}
        w,h=self.width(),self.height()
        p=QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        roundbox(p,QRectF(.5,.5,w-1,h-1),BG,11,"#344155")
        self.title(p,w)
        p.save()
        if self.feed.stale():p.setOpacity(.54)
        if self.compact:self.pills(p,w)
        else:
            p.setClipRect(1,HEADER,w-2,h-HEADER-FOOT)
            y=HEADER-self.offset
            for idx in range(4):
                y=self.gpu(p,w,y,self.feed.cards[idx] if self.feed.cards else None,idx)
            if self.max_offset:
                area=h-HEADER-FOOT
                scale=area/(area+self.max_offset)
                roundbox(p,QRectF(w-6,HEADER+self.offset*scale,3,area*scale),SOFT,1.5)
        p.restore()
        if not self.compact:self.footer(p,w,h-FOOT)
        self.mark("resize",QRectF(w-16,h-17,16,17),"拖动调整宽度")
        p.setPen(stroke(SOFT,1))
        for d in (5,9,13):
            p.drawLine(w-d-3,h-4,w-4,h-d-3)
        p.end()


def main():
    from network import CONFIG,Publisher,LanFeed,endpoint
    parser=argparse.ArgumentParser()
    parser.add_argument("--status",action="store_true")
    parser.add_argument("--connect",metavar="LAN_IPV4")
    args=parser.parse_args()
    status_only=args.status
    viewer=getattr(sys,"frozen",False)
    if viewer and not args.connect:
        args.connect=(ROOT/"relay.txt").read_text(encoding="utf8").strip()
    if args.connect:
        try:endpoint(args.connect)
        except ValueError:parser.error("Expected the host's private LAN IPv4 address.")
    app=QApplication(sys.argv)
    app.setApplicationName("Mercury Monitor")
    app.setQuitOnLastWindowClosed(False)
    app.setStyleSheet(MENU)
    conf=Path.home()/"AppData/Local/MercuryMonitor"
    conf.mkdir(exist_ok=True)
    suffix="viewer-"+args.connect if args.connect else "display"
    settings=QSettings(str(conf/(suffix+".ini")),QSettings.IniFormat)
    channel=("MercuryMonitor-Viewer-"+args.connect+"-" if args.connect else "MercuryMonitor-Local-v1-")+Path.home().name
    existing=QLocalSocket()
    existing.connectToServer(channel)
    if existing.waitForConnected(500):
        if status_only:
            if not existing.waitForReadyRead(2000):
                print("MONITOR_STATUS: No response from the local window.",file=sys.stderr)
                return 3
            print(bytes(existing.readAll()).decode())
        else:
            existing.write(b"show")
            existing.waitForBytesWritten(500)
        existing.disconnectFromServer()
        return 0
    if status_only:
        print("MONITOR_STATUS: Start Mercury Monitor first.",file=sys.stderr)
        return 2
    server=QLocalServer()
    server.setSocketOptions(QLocalServer.UserAccessOption)
    if not server.listen(channel):return 2
    sec=settings.value("interval",15,type=int)
    settings.setValue("compact",True)
    sec=sec if sec in INTERVALS else 15
    feed=LanFeed(args.connect,sec) if args.connect else Feed(sec)
    if not args.connect and CONFIG.is_file():
        cfg=json.loads(CONFIG.read_bytes())
        if cfg.get("publish_to"):
            feed.publisher=Publisher(feed,cfg["publish_to"])
            app.aboutToQuit.connect(lambda:feed.publisher.flush(True))
    panel=Panel(feed,settings)
    if args.connect:
        panel.setWindowTitle("Mercury Monitor · 局域网主机")
    def show_existing():
        while server.hasPendingConnections():
            peer=server.nextPendingConnection()
            peer.write(json.dumps(dict(pid=os.getpid(),cards=len(feed.cards),age_s=feed.age(),
                stale=feed.stale(),hold=feed.hold,interval_s=feed.interval,visible=panel.isVisible(),
                compact=panel.compact,tray=bool(panel.tray),source='LAN' if args.connect else 'SSH',
                publishing=bool(getattr(feed,'publisher',None) and feed.publisher.prev and not feed.publisher.error),samples=len(panel.history[0]))).encode())
            peer.flush()
            def request(sock=peer):
                if bytes(sock.readAll())==b"show":
                    panel.reveal()
            peer.readyRead.connect(request)
            peer.disconnected.connect(peer.deleteLater)
            if peer.bytesAvailable():request()
    server.newConnection.connect(show_existing)
    app.aboutToQuit.connect(feed.close)
    app.aboutToQuit.connect(panel.save_position)
    panel.show()
    feed.start()
    if not args.connect and feed.problem=="请在设置中配置 SSH 连接":
        QTimer.singleShot(0,panel.connection_settings)
    return app.exec()


if __name__=="__main__":
    sys.exit(main())
