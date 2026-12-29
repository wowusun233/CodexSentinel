"""Qt entry points for one drawing, a controlled pair, and the local art gallery."""
from pathlib import Path
from PySide6.QtCore import QUrl,QSize
from PySide6.QtWidgets import (QTabWidget,QFileDialog,QAbstractItemView,QListWidget,
                                QListWidgetItem,QLineEdit,QPlainTextEdit)
from PySide6.QtGui import QDesktopServices
from PySide6.QtSvg import QSvgRenderer
from design import *
from pages import note,effort_box,effort,model_box,measure
from ledger import nowstr
import pelican

def shown(app,records=(),demo=False,export=False):
    try:
        html=pelican.sample() if demo else pelican.build(app.db,records)
        if export:
            name,_=QFileDialog.getSaveFileName(app,'导出离线报告','鹈鹕骑自行车.html','HTML (*.html)')
            if not name: return
            path=Path(name)
            if path.suffix.lower() not in ('.htm','.html'): path=Path(name+'.html')
            path.write_text(html,encoding='utf8')
            return
        path=pelican.save(app.db.folder,html,demo=demo)
        if not QDesktopServices.openUrl(QUrl.fromLocalFile(str(path))):
            note(app,'报告已保存，请用浏览器打开',str(path))
    except (ValueError,OSError) as exc:
        note(app,'无法生成报告',str(exc))

def thumbnail(svg):
    img=QPixmap(108,81)
    img.fill(QColor('white'))
    src=QSvgRenderer(pelican.sanitize(svg).encode('utf8'))
    if src.isValid():
        painter=QPainter(img)
        src.render(painter)
        painter.end()
    return QIcon(img)

class Studio(QDialog):
    def __init__(self,app,history=False,focus=None):
        super().__init__(app)
        self.app=app
        self.targets=None
        self.setWindowTitle('Codex Sentinel 2.1  ·  鹈鹕骑自行车')
        area=app.screen().availableGeometry()
        self.setFixedSize(min(area.width()-14,556),min(area.height()-60,636))
        self.records=[r for r in app.db.rows if r['kind']=='visual' and not r.get('error')]
        self.tabs=QTabWidget()
        self.tabs.setStyleSheet("""
         QTabWidget::pane {border:0;}
         QTabBar::tab {padding:8px 19px;color:#99aabc;border-bottom:2px solid #26313f;font-weight:600;}
         QTabBar::tab:selected {color:#62e3bf;border-bottom:2px solid #62e3bf;}
        """)
        self.tabs.addTab(self.new_test(),'新建测试')
        self.tabs.addTab(self.gallery(focus),f'历史作品  {len(self.records)}')
        self.tabs.setCurrentIndex(1 if history else 0)
        pack(arrange(QVBoxLayout,self,18,9),
             row(label('鹈鹕骑自行车',TEXT,19,True),1,button('查看离线示例',lambda:shown(self,demo=True),'link',28)),
             (self.tabs,1))
    @property
    def db(self):
        return self.app.db
    def new_test(self):
        w=QWidget()
        target=self.app.target()
        model=target['model']
        strength=target['effort']
        self.mode=combo(['两幅同题对照','单幅测试'])
        self.mode.setMinimumWidth(150)
        self.models=[model_box(self.app.bank,model),model_box(self.app.bank,model)]
        self.levels=[effort_box('low' if strength!='low' else 'high'),effort_box(strength)]
        for control in self.levels: control.setMinimumWidth(120)
        self.blocks=[]
        box=arrange(QVBoxLayout,w,(0,13,5,8),10)
        pack(box,row(label('生成方式',MUTED,13),self.mode,1,label(pelican.VERSION,DIM,12)),
            label('用同一题面画侧视骑行的鹈鹕。对照时可换模型、调整思考强度，也可保持两组相同来观察随机波动。',MUTED,12,wrap=True))
        for i in range(2):
            card0,v=card(12,6)
            self.blocks.append(card0)
            pack(v,row(label(f'第{i+1}幅  ·  目标模型',TEXT,12,True),1,label('思考强度',MUTED,12)),
                 row((self.models[i],1),self.levels[i]))
            box.addWidget(card0)
        self.hint=label('',AMBER,12,wrap=True)
        self.start=button('核对用量',self.prepare,'go',36)
        pack(box,self.hint,rule(),label('请选目标模型支持的强度。完成后打开离线 HTML，点「揭晓来源」查看模型和用量。思考强度为请求值，CLI 或服务商可能会调整。',MUTED,12,wrap=True),
             row(button('查看题面',self.instructions,'link',28),1,button('关闭',self.reject),self.start))
        self.mode.currentIndexChanged.connect(self.changed)
        self.changed()
        return scroll(w)
    def changed(self):
        pair=self.mode.currentIndex()==0
        for i in range(2): self.blocks[i].setVisible(pair or i==1)
        self.blocks[1].findChild(QLabel).setText('第2幅  ·  目标模型' if pair else '目标模型')
        self.hint.setText(('2 次独立 CLI 会话，占 2 轮。' if pair else '1 次独立 CLI 会话，占 1 轮。')+'使用本机登录，画作保存在本地，不影响能力预警。')
    def instructions(self):
        d=QDialog(self)
        d.setWindowTitle('固定题面  ·  '+pelican.VERSION)
        d.resize(450,374)
        text=QPlainTextEdit()
        text.setReadOnly(True)
        text.setPlainText(pelican.PROMPT)
        pack(arrange(QVBoxLayout,d,14),text,button('关闭',d.accept))
        d.exec()
    def prepare(self):
        targets=[]
        for i in ([0,1] if self.mode.currentIndex()==0 else [1]):
            m=self.models[i].currentText().strip()
            if not self.app.valid_model(m,auto=True):
                return note(self,'请检查模型 ID','请填入当前账号可用的模型 ID。')
            targets.append(dict(self.app.target(),model=m,effort=effort(self.levels[i])))
        self.targets=targets
        self.accept()
    def gallery(self,focus):
        box=QWidget()
        root=arrange(QVBoxLayout,box,(0,12,0,1),9)
        self.search=QLineEdit()
        self.search.setPlaceholderText('搜索目标模型、CLI 返回的型号、思考强度、时间或服务配置')
        self.items=QListWidget()
        self.items.setIconSize(QSize(96,72))
        self.items.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.items.setSelectionMode(QAbstractItemView.SelectionMode.MultiSelection)
        self.items.setStyleSheet("""
            QListWidget {background:#111821;border:0;outline:none;}
            QListWidget::item {background:#19212c;border:1px solid #2b3644;border-radius:9px;
                padding:8px;margin:2px 0;color:#d4dfea;font-size:12px;}
            QListWidget::item:selected {background:#163632;color:#92f0d5;border:1px solid #52bca3;}
        """)
        self.details=label('',MUTED,12,wrap=True)
        self.details.setMinimumHeight(50)
        self.open=button('打开 HTML',self.open_html,'go')
        self.export=button('导出 HTML',lambda:self.open_html(True))
        self.svg=button('保存 SVG',self.save_svg)
        self.query=''
        self.limit=30
        self.focus=focus
        self.more=button('加载更多',self.extend,'link',24)
        pack(root,row((self.search,1),button('导入 HTML',self.import_html,'link',26)),row(label('选一幅查看，选两幅对比。每幅标注目标模型与请求强度。',DIM,12),1,self.more),
             (self.items,1),self.details,row(self.svg,1,self.export,self.open))
        self.search.textChanged.connect(self.filter)
        self.items.itemSelectionChanged.connect(self.change_selection)
        self.items.itemDoubleClicked.connect(lambda item:shown(self,[self.records[item.data(Qt.ItemDataRole.UserRole)]]))
        self.fill()
        return box
    def filter(self,value):
        self.query=value.strip().casefold()
        self.limit=30
        self.focus=None
        self.fill()
    def import_html(self):
        import sys
        base=Path(sys.executable).parent if getattr(sys,'frozen',False) else pelican.ROOT/'dist-v2.1'
        file,_=QFileDialog.getOpenFileName(self,'导入本地作品或参考图库',str(base),'HTML (*.html *.htm)')
        if not file: return
        try:
            path=Path(file)
            if path.stat().st_size>32*1024*1024: raise ValueError('文件不能超过 32 MiB。')
            count=pelican.import_report(self.db,path.read_text(encoding='utf8'))
        except (OSError,ValueError) as exc:
            return note(self,'未能导入',str(exc))
        self.items.clear()
        self.records=[r for r in self.db.rows if r['kind']=='visual' and not r.get('error')]
        self.tabs.setTabText(1,f'历史作品  {len(self.records)}')
        self.search.clear()
        self.filter('')
        if self.app.tab==1: self.app.history.refresh()
        self.details.setText(f'新导入 {count} 幅。已跳过重复作品，可与本机新生成的图一起勾选对比。')
    def extend(self):
        self.limit+=30
        self.fill()
    def fill(self):
        keep={r['id'] for r in self.selection()}
        self.items.blockSignals(True)
        self.items.clear()
        more=False
        for i,r in enumerate(self.records):
            time=nowstr(r['ts'])
            name=r['model']+'   /   请求强度 '+(r.get('effort') or '默认')+('   ·   导入' if r.get('imported') else '')
            info=f"{time}    ·    {measure(r['seconds'])}    ·    {r['version']}"
            usage='输入 '+number(r.get('input_tokens'))+'    输出 '+number(r.get('output_tokens'))+'    推理 '+number(r.get('reasoning_tokens'))
            src=f"{r['source']} / {r['provider']}    ·    CLI 返回 {r.get('reported') or '未提供'} / {r.get('reported_effort') or '未提供'}"
            text='\n'.join([name,info,usage,src])
            if self.query not in text.casefold(): continue
            selected=(r['id'] in keep or self.focus and (self.focus['id']==r['id'] or
                    (self.focus.get('pair') and self.focus['pair']==r.get('pair'))))
            if self.items.count()>=self.limit and not selected:
                more=True
                continue
            item=QListWidgetItem(text)
            item.setData(Qt.ItemDataRole.UserRole,i)
            item.setToolTip(text)
            try: item.setIcon(thumbnail(self.db.artwork(r['id'])))
            except ValueError: pass
            self.items.addItem(item)
            if selected: item.setSelected(True)
        self.focus=None
        self.items.blockSignals(False)
        self.more.setVisible(more)
        self.change_selection()
        if self.items.selectedItems(): self.items.scrollToItem(self.items.selectedItems()[0])
    def selection(self):
        return [self.records[it.data(Qt.ItemDataRole.UserRole)] for it in self.items.selectedItems()]
    def change_selection(self):
        rows=self.selection()
        n=len(rows)
        self.open.setEnabled(1<=n<=2)
        self.export.setEnabled(1<=n<=2)
        self.svg.setEnabled(n==1)
        self.open.setText('对比 HTML' if n==2 else '打开 HTML')
        if n>2: msg='最多一次对比两幅，请取消多余的选择。'
        elif n:
            msg='\n'.join(f"#{r['id']}   {r['model']}   /   {r.get('effort') or '默认'}    ·    {nowstr(r['ts'])}" for r in rows)
        elif self.records: msg='选取两幅相同题面的历史作品即可盲评，不会发起新请求。'
        else: msg='还没有作品。先在新建测试里画一幅，或打开右上角的离线示例。'
        self.details.setText(msg)
    def open_html(self,export=False):
        shown(self,self.selection(),export=export)
    def save_svg(self):
        r=self.selection()[0]
        name,_=QFileDialog.getSaveFileName(self,'保存作品',f"鹈鹕-{r['id']}.svg",'SVG (*.svg)')
        if name:
            try: Path(name).write_text(pelican.sanitize(self.db.artwork(r['id'])),encoding='utf8')
            except (OSError,ValueError) as exc: note(self,'无法保存',str(exc))

def open_studio(app,history=False,focus=None):
    if app.busy: return app.message('请等待当前任务完成',AMBER)
    if not app.isVisible() or app.ismini: app.show_full()
    dlg=Studio(app,history,focus)
    accepted=dlg.exec()
    targets=dlg.targets
    dlg.deleteLater()
    if accepted and targets:
        app.request('visual',targets[0],artists=targets)
