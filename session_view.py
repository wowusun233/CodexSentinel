"""Read-only session selection and estimates of the latest context footprint."""
import queue
import threading
from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QListWidget,QListWidgetItem,QLineEdit,QProgressBar
from design import *
import telemetry

def context_stats(data):
    def count(key):
        n=data.get(key)
        return n if type(n) is int and n>=0 else None
    used=count('context_used')
    cap=count('context_limit') or None
    part=used/cap if cap and used is not None else None
    left=max(0,cap-used) if part is not None else None
    tone=DIM
    if part is not None:
        tone=RED if part>=.9 else (AMBER if part>=.75 else MINT)
        percentage=f'{part:.0%}'
        if 0<part<.01: percentage='<1%'
        elif .99<part<1: percentage='>99%'
        caption=f'约 {percentage}   ·   {number(used)} / {number(cap)}'
    elif used is not None:
        caption=f'约 {number(used)} token   ·   上限未知'
    elif cap:
        caption=f'等待用量   ·   窗口 {number(cap)}'
    else:
        caption='等待会话用量'
    return dict(used=used,limit=cap,fraction=part,remaining=left,tone=tone,caption=caption)

def session_title(d):
    title=d.get('label')
    if title: return ' '.join(title.split())
    sid=d.get('session_id') or d.get('id')
    return ' · '.join(filter(None,[d.get('project'),sid[-8:] if sid else ''])) or '等待会话'

def exact(n):
    return '—' if n is None else f'{n:,}'

class ContextMeter(QWidget):
    def __init__(self):
        super().__init__()
        self.usage=label('',MUTED,12,True)
        self.remaining=label('',MUTED,11)
        self.bar=QProgressBar()
        self.bar.setTextVisible(False)
        self.bar.setRange(0,1000)
        self.bar.setFixedHeight(6)
        self.bar.setAccessibleName('当前上下文使用比例')
        pack(arrange(QVBoxLayout,self,0,4),row(label('上下文',MUTED,12),self.usage,1,self.remaining,space=6),self.bar)
        self.refresh({})
    def refresh(self,d):
        x=context_stats(d)
        f=x['fraction']
        tone=x['tone']
        tint(self.usage,tone,12,True).setText(x['caption'])
        self.remaining.setText('余 '+number(x['remaining']) if f is not None else '')
        self.bar.setStyleSheet('QProgressBar::chunk {background:'+tone+';border-radius:3px;}')
        self.bar.setValue(round(1000*min(f,1)) if f is not None else 0)
        tip='用量约 '+exact(x['used'])+'    窗口 '+exact(x['limit'])+'    余量约 '+exact(x['remaining'])+' token'
        self.setToolTip(tip+'\n'+(d.get('context_source') or '等待日志报告最近一次请求的用量。'))

class SessionPicker(QDialog):
    def __init__(self,owner):
        super().__init__(owner)
        self.owner=owner
        self.selected=owner.cfg['session_id']
        self.current=self.selected or owner.live.get('session_id')
        self.setWindowTitle('选择监测会话')
        screen=owner.screen().availableGeometry()
        self.setFixedSize(min(498,screen.width()-14),min(556,screen.height()-58))
        self.search=QLineEdit()
        self.search.setPlaceholderText('搜索会话标题、项目、模型或会话 ID')
        self.items=QListWidget()
        self.items.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.items.setTextElideMode(Qt.TextElideMode.ElideRight)
        self.items.setStyleSheet("""
            QListWidget {background:#111821; border:0;outline:none;}
            QListWidget::item {background:#19212c; border:1px solid #2b3644; border-radius:9px;
                padding:10px 12px; margin:2px 1px; color:#cbd9e7;}
            QListWidget::item:hover {background:#222f3d;}
            QListWidget::item:selected {background:#163632; color:#92f0d5; border:1px solid #52bca3;}
        """)
        self.status=label('',DIM,12,wrap=True)
        self.refresh_btn=button('刷新',self.load,'link',25)
        self.lock=button('锁定会话',self.confirm,'go')
        self.lock.setEnabled(False)
        self.follow=button('自动跟随',self.automatic)
        self.search.textChanged.connect(self.apply_filter)
        self.items.currentItemChanged.connect(lambda r:self.lock.setEnabled(r is not None))
        self.items.itemDoubleClicked.connect(lambda _:self.confirm())
        self.entries=[]
        self.inbox=queue.SimpleQueue()
        self.timer=QTimer(self)
        self.timer.timeout.connect(self.receive)
        pack(arrange(QVBoxLayout,self,18,10),
             row(label('监测会话',TEXT,17,True),label('已锁定' if self.selected else '自动跟随中',MINT,12),1,self.refresh_btn),
             label('锁定后只看选中的主会话。自动跟随会切到最近有新记录的主会话。切换不会改变主动测试的模型。',MUTED,12,wrap=True),
             self.search,(self.items,1),self.status,
             row(self.follow,1,button('取消',self.reject),self.lock))
        self.load()
    def load(self):
        self.refresh_btn.setEnabled(False)
        self.status.setText('正在读取本机主会话…')
        out=self.inbox
        root=self.owner.monitor.root
        def work():
            try: out.put(telemetry.Monitor(root).sessions(limit=200))
            except Exception: out.put(None)
        self.timer.start(45)
        threading.Thread(target=work,daemon=True).start()
    def receive(self):
        try: rows=self.inbox.get_nowait()
        except queue.Empty: return
        self.timer.stop()
        self.refresh_btn.setEnabled(True)
        self.entries=rows or []
        self.apply_filter()
        if rows is None: self.status.setText('无法读取本机日志，请确认会话目录可用。')
    def apply_filter(self):
        query=self.search.text().strip().casefold()
        self.items.clear()
        chosen=None
        for r in self.entries:
            sid=r['id']
            project=r.get('project') or ''
            model=r.get('model') or ''
            title=session_title(r)
            if query and query not in ' '.join([title,project,model,sid]).casefold(): continue
            part=context_stats(r)['fraction']
            window=f'窗 {part:.0%}' if part is not None else ''
            subtitle='  ·  '.join(filter(None,[when(r.get('last_at')),window,project if r.get('label') else '',model,sid[-8:] if r.get('label') else '']))
            prefix='当前   ' if sid==self.current else ''
            item=QListWidgetItem(prefix+title+'\n'+subtitle)
            item.setData(Qt.ItemDataRole.UserRole,sid)
            item.setToolTip('会话 ID   '+sid)
            self.items.addItem(item)
            if sid==self.current: chosen=item
        if chosen: self.items.setCurrentItem(chosen)
        elif self.items.count(): self.items.setCurrentRow(0)
        n=self.items.count()
        self.lock.setEnabled(bool(n))
        self.status.setText(f'显示 {n} / {len(self.entries)} 个主会话   ·   最多列出最近 200 个' if n else
                            ('没有符合条件的主会话。' if query else '未找到可读取的主会话。'))
    def automatic(self):
        self.selected=''
        self.accept()
    def confirm(self):
        item=self.items.currentItem()
        if item:
            self.selected=item.data(Qt.ItemDataRole.UserRole)
            self.accept()
