"""Qt components and handcrafted vector artwork for Sentinel."""
from PySide6.QtCore import Qt, QRectF, QPointF, QSize, QEvent
from PySide6.QtGui import (QPainter,QBrush,QColor,QPen,QLinearGradient,QRadialGradient,QPainterPath,
                           QFont,QIcon,QPixmap)
from PySide6.QtWidgets import (QWidget,QFrame,QLabel,QPushButton,QVBoxLayout,QHBoxLayout,
    QGridLayout,QComboBox,QSizePolicy,QScrollArea,QDialog,QApplication)
import math
import time
from datetime import datetime
from ledger import WARN,CHECK

APP_VERSION='2.2.3'
BG='#10151c'
CARD='#171e28'
MINT='#62e3bf'
TEXT='#edf3fb'
MUTED='#99aabc'
DIM='#8194a9'
AMBER='#ffca7c'
RED='#ff9189'
VIOLET='#b3a3fc'
LINE='#2b3644'
CENTER=Qt.AlignmentFlag.AlignCenter
RIGHT=Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter
LEFT=Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter

STYLE="""
QWidget {font-family:'Microsoft YaHei UI','Segoe UI';font-size:13px;color:#edf3fb}
QDialog, QMenu, QComboBox QAbstractItemView {background:#111821;}
QDialog {border:1px solid #2b3644;}
QLabel, QScrollArea, QScrollArea > QWidget > QWidget, QCheckBox {background:transparent;border:0;}
QFrame#card {background:#171e28;border:1px solid #293443;border-radius:14px;}
QFrame#inset {background:#111821;border-radius:9px;}
QFrame#rule {background:#293443;}
QFrame#tabs {background:#0c1016;border-radius:10px;}
QPushButton {background:#263140; border:1px solid #344151; color:#e5edf6;
    border-radius:8px; font-weight:500; padding:5px 11px; min-height:22px}
QPushButton:hover {background:#314054;border-color:#506279}
QPushButton:pressed {background:#162632;}
QPushButton#go {background:#62e3bf;border:1px solid #62e3bf;color:#082e27;font-weight:700;}
QPushButton#go:hover {background:#87f1d1;}
QPushButton#go:pressed {background:#51c9a7;}
QPushButton#stop {color:#ffaba4;background:#402a30;border-color:#55353f}
QPushButton#icon,QPushButton#link,QPushButton#tab {padding:1px 4px; background:transparent; border:none; color:#a6b7cb;}
QPushButton#tab {font-weight:500; padding:3px 6px; border-radius:7px;}
QPushButton#icon:hover,QPushButton#tab:hover {background:#212d3a;color:white}
QPushButton#link {color:#62e3bf;}
QPushButton#link:hover {color:#a8ffe1;}
QPushButton#tab:checked {background:#25313f;color:#eff7ff;font-weight:600;}
QPushButton#icon:checked {background:#1b3936}
QPushButton:disabled,QPushButton#go:disabled,QPushButton#link:disabled {color:#778699;background:#222d38;border-color:#222d38;}
QLineEdit,QComboBox,QSpinBox,QTextEdit,QPlainTextEdit {background:#0d131a;color:#e5edf6;padding:5px 9px; min-height:21px;
    border:1px solid #344151;selection-background-color:#246756; border-radius:7px;}
QLineEdit:focus,QComboBox:focus,QSpinBox:focus {border:1px solid #51caaa}
QComboBox:editable {padding:0px 4px;min-height:31px}
QComboBox QLineEdit {border:none; padding:2px 5px;}
QComboBox QAbstractItemView {outline:none; selection-background-color:#245048; selection-color:white; padding:4px}
QComboBox QAbstractItemView::item {min-height:25px;}
QCheckBox {spacing:7px;}
QCheckBox::indicator {width:15px;height:15px; background:#101720; border:1px solid #4e6173; border-radius:4px;}
QCheckBox::indicator:checked {background:#62e3bf; border:3px solid #204b43;width:11px;height:11px;}
QMenu {border:1px solid #344151; padding:5px;}
QMenu::item {padding:7px 22px;}
QMenu::item:selected {background:#284a46;border-radius:5px;}
QScrollBar:vertical {background:transparent;width:6px; margin:0;}
QScrollBar::handle:vertical {background:#374657;min-height:22px;border-radius:3px}
QScrollBar::add-line:vertical,QScrollBar::sub-line:vertical {height:0px;}
QScrollBar::add-page:vertical,QScrollBar::sub-page:vertical {background:transparent;}
QToolTip {background:#293546;color:#e9f5ff;border:0;padding:4px}
QProgressBar {background:#25313e;border-radius:2px;border:0}
QProgressBar::chunk {background:#62e3bf;border-radius:2px;}
"""
def color(status):
    if status in WARN or status=='检测失败':
        return RED
    if status in CHECK or status in ('轻微波动','仅存原文'):
        return AMBER
    if status in ('指纹匹配','基线内','分词器匹配','运行中','工具正常'):
        return MINT
    return MUTED

def percent(val):
    if val is None: return '—'
    return '<0.1%' if 0<val<.001 else f'{val:.1%}'

def number(v):
    if v is None: return '—'
    if v>=1e6: return f'{v/1e6:.2f}M'
    if v>=10000: return f'{v/1e3:.1f}k'
    return f'{v:,}'

def when(ts):
    if not ts: return '尚无记录'
    age=max(0,int(time.time()-ts))
    if age<60: return '刚刚'
    if age<3600: return f'{age//60} 分钟前'
    if age<86400: return f'{age//3600} 小时前'
    return datetime.fromtimestamp(ts).strftime('%m/%d %H:%M')

def label(s='',c=TEXT,size=13,bold=False,align=None,wrap=False):
    w=QLabel(s)
    w.setTextFormat(Qt.TextFormat.PlainText)
    tint(w,c,size,bold)
    if align: w.setAlignment(align)
    w.setWordWrap(wrap)
    return w

def tint(w,c,size=13,bold=False):
    w.setStyleSheet(f'color:{c}; font-size:{size}px; font-weight:{600 if bold else 400};')
    return w

def clipped(w,s,width):
    w.setToolTip(str(s))
    w.setText(w.fontMetrics().elidedText(str(s),Qt.TextElideMode.ElideRight,width))

def button(s,fn,kind='',h=34):
    w=QPushButton(s)
    w.setAutoDefault(False)
    w.setCursor(Qt.CursorShape.PointingHandCursor)
    w.setObjectName(kind)
    if fn: w.clicked.connect(lambda _=False: fn())
    if h: w.setFixedHeight(h)
    return w

def combo(items):
    w=QComboBox()
    w.addItems(items)
    w.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
    w.setMinimumContentsLength(3)
    return w

def pack(lyt,*children):
    for w in children:
        if isinstance(w,int): lyt.addStretch(w)
        elif isinstance(w,tuple): lyt.addWidget(*w)
        elif isinstance(w,QWidget): lyt.addWidget(w)
        elif w is not None: lyt.addLayout(w)
    return lyt

def arrange(kind,owner=None,pad=0,space=8):
    layout=kind(owner) if owner else kind()
    layout.setContentsMargins(*((pad,)*4 if isinstance(pad,int) else pad))
    layout.setSpacing(space)
    return layout
def row(*items,space=8):
    return pack(arrange(QHBoxLayout,space=space),*items)
def col(*items,space=8):
    return pack(arrange(QVBoxLayout,space=space),*items)
def card(pad=15,space=10,kind='card',horizontal=False):
    w=QFrame()
    w.setObjectName(kind)
    return w,arrange(QHBoxLayout if horizontal else QVBoxLayout,w,pad,space)

def rule():
    w=QFrame()
    w.setObjectName('rule')
    w.setFixedHeight(1)
    return w

def scroll(widget):
    s=QScrollArea()
    s.setWidgetResizable(True)
    s.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
    s.setFrameShape(QFrame.Shape.NoFrame)
    s.setWidget(widget)
    return s

def stroke(c,width=1.7):
    return QPen(QBrush(QColor(c)),width,Qt.PenStyle.SolidLine,Qt.PenCapStyle.RoundCap,Qt.PenJoinStyle.RoundJoin)

def icon(name,c=MUTED):
    pix=QPixmap(72,72)
    pix.fill(Qt.GlobalColor.transparent)
    p=QPainter(pix)
    p.scale(3,3)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.setPen(stroke(c,1.8))
    def line(*points):
        for a,b in zip(points,points[1:]):
            p.drawLine(QPointF(*a),QPointF(*b))
    if name=='pin':
        line((9,4),(19,4),(17,6),(17,10),(20,14),(6,14),(10,10),(10,6),(9,4))
        line((13,14),(13,21))
    if name=='close':
        line((6,6),(18,18));line((6,18),(18,6))
    if name=='min':
        line((5,14),(19,14))
    if name=='mini':
        p.drawRoundedRect(QRectF(3,5,18,14),3,3)
        p.fillRect(QRectF(11,11,7,5),QColor(c))
    if name=='expand':
        line((5,10),(5,5),(10,5));line((14,19),(19,19),(19,14))
        line((5,5),(19,19))
    if name=='scan':
        for i in range(4):
            line((4,9),(4,5),(5,4),(9,4))
            p.translate(12,12);p.rotate(90);p.translate(-12,-12)
        line((6,12),(18,12))
    if name=='pulse':
        line((2,12),(7,12),(10,4),(14,20),(17,12),(22,12))
    if name=='stats':
        line((5,19),(5,13));line((12,19),(12,5));line((19,19),(19,9))
    if name=='history':
        p.drawArc(QRectF(4,4,16,16),145*16,-296*16)
        line((3,5),(3,10),(8,10));line((12,8),(12,12),(15,14))
    if name=='sliders':
        for x,y in ((8,7),(16,17)):
            line((3,y),(x-2,y));line((x+2,y),(21,y))
            p.drawEllipse(QPointF(x,y),2.3,2.3)
    if name=='shield':
        p.setBrush(QColor(c));p.setPen(Qt.PenStyle.NoPen)
        path=QPainterPath(QPointF(12,1))
        path.lineTo(21,4.8);path.lineTo(21,11)
        path.quadTo(21,18,12,23);path.quadTo(3,18,3,11)
        path.lineTo(3,4.8);path.closeSubpath()
        p.drawPath(path)
        p.setPen(stroke('#0a2523',2))
        line((6,11.5),(9,11.5),(11,8),(13.5,15.5),(15,11.5),(18,11.5))
    p.end()
    return QIcon(pix)

def tool(name,tip,fn):
    b=button('',fn,'icon',28)
    b.setIcon(icon(name))
    b.setIconSize(QSize(18,18))
    b.setFixedWidth(28)
    b.setAccessibleName(tip)
    b.setToolTip(tip)
    return b

def tagged(s,fn,kind,art):
    w=button(s,fn,kind,39)
    w.setIcon(icon(art,'#0a3025' if kind=='go' else TEXT))
    w.setIconSize(QSize(19,19))
    return w

class Fingerprint(QWidget):
    """Contour lines of an original fingerprint, swept by a scan line only while sampling."""
    def __init__(self):
        super().__init__()
        self.setFixedSize(128,127)
        self.phase=None
        self.accent=MINT

    def paintEvent(self,event):
        p=QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.translate(64,63)
        halo=QRadialGradient(0,0,64)
        a=QColor(self.accent)
        a.setAlpha(34)
        halo.setColorAt(0,a)
        a.setAlpha(0)
        halo.setColorAt(1,a)
        p.fillRect(-64,-64,128,128,halo)
        p.setPen(stroke('#38555a',1.4))
        for _ in range(4):
            p.drawLine(-55,-43,-55,-53);p.drawLine(-55,-53,-45,-53)
            p.rotate(90)
        p.save()
        p.rotate(16)
        grad=QLinearGradient(-34,-40,32,48)
        grad.setColorAt(0,QColor('#426967'))
        grad.setColorAt(.4,QColor(self.accent))
        grad.setColorAt(1,QColor('#448f95'))
        p.setPen(QPen(QBrush(grad),2.3,Qt.PenStyle.SolidLine,Qt.PenCapStyle.RoundCap))
        for i in range(9):
            r=4.3+i*4.55
            top=-5-r*1.07
            left=20+i*1.8 if i<6 else 13-(i-6)*9
            right=42-i*1.6 if i<6 else 23-(i-6)*7
            path=QPainterPath(QPointF(-r-8+1.2*i,left))
            path.cubicTo(-r-1,left*.42,-r,3,-r,-5)
            path.cubicTo(-r,top+r*.45,-r*.6,top,0,top)
            path.cubicTo(r*.6,top,r,top+r*.5,r,-5)
            path.cubicTo(r,5,r+1,right*.6,r+8,right)
            if i in (2,4,6,7,8):
                mid={2:.185,4:.58,6:.73,7:.29,8:.43}[i]
                for j,k in ((0,mid-.026),(mid+.026,1)):
                    part=QPainterPath(path.pointAtPercent(j))
                    for n in range(1,88): part.lineTo(path.pointAtPercent(j+(k-j)*n/87))
                    p.drawPath(part)
            else: p.drawPath(path)
        path=QPainterPath(QPointF(0,-5))
        path.cubicTo(0,20,-5,28,-18,42)
        p.drawPath(path)
        for x in (-3,2,7):
            path=QPainterPath(QPointF(x+3,25+abs(x)))
            path.quadTo(x+1,37,x-6,45)
            p.drawPath(path)
        p.restore()
        if self.phase is not None:
            y=int(47*math.sin(self.phase))
            p.setPen(stroke('#c6ffef',1.7))
            p.drawLine(-55,y,55,y)
        p.end()

class Trend(QWidget):
    def __init__(self):
        super().__init__()
        self.setFixedHeight(149)
        self.data=[]
        self.hours=24
    def load(self,items,hours):
        self.data=items
        self.hours=hours
        self.update()
    def paintEvent(self,e):
        p=QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        w=self.width()-30
        end=time.time()
        start=end-self.hours*3600
        p.setFont(QFont('Segoe UI',8))
        for y,v in ((10,'100'),(52,'50'),(94,'0')):
            p.setPen(QColor(DIM));p.drawText(QRectF(0,y-8,21,16),RIGHT,v)
            p.setPen(stroke('#2a3744',1));p.drawLine(29,y,self.width(),y)
        for i in range(4):
            ts=start+(end-start)*i/3
            dt=datetime.fromtimestamp(ts)
            p.setPen(QColor(DIM))
            p.drawText(QRectF(28+(w-45)*i/3,96,45,17),CENTER,dt.strftime('%H:%M' if self.hours==24 else '%m/%d'))
        if not self.data:
            p.setPen(QColor(MUTED))
            p.drawText(QRectF(30,15,w,64),CENTER,'此时段还没有检测记录')
        heat=[0]*24
        for kind,tone in (('bench',VIOLET),('finger',MINT)):
            previous={}
            for r in reversed(self.data):
                if r['kind']!=kind: continue
                if r['status'] in WARN+CHECK:
                    heat[datetime.fromtimestamp(r['ts']).hour]+=1
                val=r.get('score') if kind=='bench' else r.get('probability')
                if val is None: continue
                point=QPointF(30+(w-5)*min(1,max(0,(r['ts']-start)/(end-start))),94-84*(val/100 if kind=='bench' else val))
                p.setPen(stroke(tone,1.7))
                group=tuple(r.get(k) for k in ('model','effort','source','provider','version','profile','path_mode'))
                if group in previous: p.drawLine(previous[group],point)
                p.setBrush(QColor(tone));p.drawEllipse(point,2.1,2.1)
                previous[group]=point
        p.setPen(Qt.PenStyle.NoPen)
        for i,count in enumerate(heat):
            c=QColor(AMBER if count else '#2b3847')
            if count: c.setAlpha(min(255,110+count*40))
            p.setBrush(c)
            p.drawRoundedRect(QRectF(30+i*w/24,118,w/24-2,11),2,2)
        p.setPen(QColor(DIM))
        for i in (0,6,12,18,23):
            p.drawText(QRectF(23+i*w/24,130,23,16),CENTER,str(i).zfill(2))
        p.end()
