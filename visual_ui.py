"""The Qt gallery only uses native symbols for untrusted HTML animations."""
from pathlib import Path
from PySide6.QtCore import QUrl,QSize
from PySide6.QtWidgets import (QTabWidget,QFileDialog,QAbstractItemView,QListWidget,
                                QListWidgetItem,QLineEdit)
from PySide6.QtGui import QDesktopServices
from PySide6.QtSvg import QSvgRenderer
from design import *
from pages import note,effort_box,effort,model_box,measure,EFFORTS
from ledger import nowstr
import pelican
import motion_report
import motion_run
import motion_library as refs
import source_view

def artworks(db):
    return [r for r in db.rows if (r['kind'] in ('motion','visual') and not r.get('error'))
            or (r['kind']=='motion' and (r.get('has_original') or r.get('artifact_source')=='reply'))]

def compatible(rows):
    return (1<=len(rows)<=2 and not any(r.get('error') for r in rows)
            and len({(r['kind'],r['version']) for r in rows})==1)

def open_original(app,r):
    """Launch the exact extracted HTML in the user's normal browser."""
    try:
        html=r['svg'] if r.get('reference') else app.db.artwork(r['id'])
        path=motion_report.save_original(app.db.folder,html,r)
        if not QDesktopServices.openUrl(QUrl.fromLocalFile(str(path))):
            note(app,'原作已保存，请用浏览器打开',str(path))
    except (OSError,ValueError) as exc:
        note(app,'无法打开原作',str(exc))

def shown(app,records=(),demo=False,export=False):
    try:
        if not demo and not compatible(records):
            raise ValueError('请选一至两份同一题面的作品。')
        report=motion_report if demo or records[0]['kind']=='motion' else pelican
        # Comparisons and exported reports add playback controls to copies.
        if demo:
            html=report.sample()
        elif any(r.get('reference') for r in records):
            html=refs.comparison(app.db,records)
        else:
            html=report.build(app.db,records)
        if export:
            stem='鹈鹕骑自行车-动画' if report is motion_report else '鹈鹕骑自行车-静态'
            name,_=QFileDialog.getSaveFileName(app,'导出离线报告',stem+'.html','HTML (*.html)')
            if not name: return
            path=Path(name)
            if path.suffix.lower() not in ('.htm','.html'): path=Path(name+'.html')
            path.write_text(html,encoding='utf8')
            return
        path=report.save(app.db.folder,html,demo=demo)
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

def playback_icon(animated):
    """Only trust our own paths for the gallery thumbnail. Never inspect the DOM."""
    image=QPixmap(192,144)
    image.fill(QColor('#10242b' if animated else '#30291d'))
    color=QColor(MINT if animated else AMBER)
    painter=QPainter(image)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.setPen(stroke(color.name(),4))
    painter.drawEllipse(QRectF(63,30,66,66))
    if animated:
        triangle=QPainterPath()
        triangle.moveTo(89,48)
        triangle.lineTo(110,63)
        triangle.lineTo(89,78)
        triangle.closeSubpath()
        painter.fillPath(triangle,color)
    else:
        painter.drawLine(87,51,87,75)
        painter.drawLine(105,51,105,75)
    painter.setPen(stroke('#475269',4))
    painter.drawLine(28,117,164,117)
    painter.setPen(stroke(color.name(),4))
    painter.drawLine(28,117,80,117)
    painter.setBrush(color)
    painter.drawEllipse(QPointF(80,117),4,4)
    painter.end()
    return QIcon(image)

class Studio(QDialog):
    def __init__(self,app,history=False,focus=None,references=False):
        super().__init__(app)
        self.app=app
        self.targets=None
        self.setWindowTitle(f'Codex Sentinel {APP_VERSION}  ·  鹈鹕骑行与动画对比')
        area=app.screen().availableGeometry()
        self.setFixedSize(min(area.width()-14,584),min(area.height()-54,688))
        self.ref_selected=None
        self.ref_data=refs.library()
        self.references=self.ref_data['works']
        self.ref_ids={r['run_id'] for r in self.references}
        self.records=artworks(app.db)
        self.icons={flag:playback_icon(flag) for flag in (False,True)}
        self.tabs=QTabWidget()
        self.tabs.setStyleSheet("""
         QTabWidget::pane {border:0;}
         QTabBar::tab {padding:8px 19px;color:#99aabc;border-bottom:2px solid #26313f;font-weight:600;}
         QTabBar::tab:selected {color:#62e3bf;border-bottom:2px solid #62e3bf;}
        """)
        self.new_index=self.tabs.addTab(self.new_test(),'新建测试')
        self.ref_index=self.tabs.addTab(self.reference_view(),f'参考模型  {len(self.references)}')
        self.history_index=self.tabs.addTab(self.gallery(focus),f'历史作品  {len(self.records)}')
        self.tabs.setCurrentIndex(self.ref_index if references else self.history_index if history else self.new_index)
        if focus and focus.get('reference_run_id') and self.compare_local.isEnabled():
            self.pick_local()
        pack(arrange(QVBoxLayout,self,18,9),
             row(label('鹈鹕骑自行车',TEXT,19,True),label('SVG 动画',MINT,13,True),1,button('播放离线示例',lambda:shown(self,demo=True),'link',28)),
             (self.tabs,1))
    @property
    def db(self):
        return self.app.db
    def new_test(self):
        w=QWidget()
        target=self.app.target()
        model=target['model']
        strength=target['effort']
        self.mode=combo(['同题动画对照','单次动画测试','与内置参考对比'])
        self.mode.setMinimumWidth(150)
        try: self.catalog=motion_run.supported_levels()
        except (OSError,ValueError,TypeError,KeyError,AttributeError): self.catalog={}
        self.models=[model_box(self.app.bank,model),model_box(self.app.bank,model)]
        self.levels=[effort_box('low' if strength!='low' else 'high'),effort_box(strength)]
        for n,control in enumerate(self.levels):
            control.setMinimumWidth(120)
            if self.catalog:
                self.models[n].clear()
                self.models[n].addItems(list(self.catalog))
                self.models[n].setCurrentText(model)
            self.models[n].currentTextChanged.connect(lambda text,i=n:self.refresh_effort(i,text))
            self.refresh_effort(n,model)
        self.blocks=[]
        box=arrange(QVBoxLayout,w,(0,13,5,8),10)
        question,content=card(12,6,'inset')
        pack(content,label('唯一用户题面',MINT,12,True),label(motion_report.PROMPT,TEXT,13,True,wrap=True))
        pack(box,row(label('生成方式',MUTED,13),self.mode,1,label(motion_report.VERSION,DIM,12)),question,
            label('每次在独立空目录生成，不带模板、历史作品或其他用户提示。Codex 内置指令和管理策略仍然生效。',MUTED,12,wrap=True))
        self.ref_info=label('',MINT,13,True,wrap=True)
        self.ref_banner,v=card(12,6)
        pack(v,row((self.ref_info,1),button('更换参考',lambda:self.tabs.setCurrentIndex(self.ref_index),'link',26)))
        box.addWidget(self.ref_banner)
        for i in range(2):
            card0,v=card(12,6)
            self.blocks.append(card0)
            pack(v,row(label(f'第 {i+1} 组  ·  目标模型',TEXT,12,True),1,label('思考强度',MUTED,12)),
                 row((self.models[i],1),self.levels[i]))
            box.addWidget(card0)
        self.hint=label('',AMBER,12,wrap=True)
        self.start=button('核对用量',self.prepare,'go',36)
        pack(box,self.hint,rule(),label('单次测试直接打开原作，对照测试打开盲评报告。每份回复均保存在「历史作品」，可查看原文或单独打开 HTML。',MUTED,12,wrap=True),
             row(1,button('关闭',self.reject),self.start))
        self.mode.currentIndexChanged.connect(self.changed)
        self.changed()
        return scroll(w)
    def refresh_effort(self,index,name):
        menu=self.levels[index]
        prior=menu.currentText()
        choices=self.catalog.get(name.strip()) or EFFORTS[1:]
        menu.clear()
        menu.addItems(['默认',*choices])
        if prior in choices: menu.setCurrentText(prior)
    def changed(self):
        pair=self.mode.currentIndex()==0
        use_ref=self.mode.currentIndex()==2
        self.ref_banner.setVisible(use_ref)
        if use_ref:
            if self.active_reference() is None:
                self.ref_model.setCurrentIndex(0)
                self.ref_level.setCurrentIndex(0)
            self.ref_info.setText('内置参考    '+refs.title(self.active_reference()))
        for i in range(2): self.blocks[i].setVisible(pair or i==1)
        self.blocks[1].findChild(QLabel).setText('第 2 组  ·  目标模型' if pair else '目标模型')
        self.hint.setText(('2 次独立 CLI 会话，占 2 轮。' if pair else '1 次独立 CLI 会话，占 1 轮。')+'使用本机登录，作品保存在本地，不影响能力预警。')
        if use_ref:self.hint.setText('只生成 1 份新作，占 1 轮。完成后与内置作品盲评，参考内容不会发给模型。')
    def prepare(self):
        targets=[]
        for i in ([0,1] if self.mode.currentIndex()==0 else [1]):
            m=self.models[i].currentText().strip()
            if not self.app.valid_model(m,auto=True):
                return note(self,'请检查模型 ID','请填入当前账号可用的模型 ID。')
            targets.append(dict(self.app.target(),model=m,effort=effort(self.levels[i]),provider='openai'))
        self.ref_selected=self.active_reference() if self.mode.currentIndex()==2 else None
        self.targets=targets
        self.accept()
    def reference_view(self):
        view=QWidget()
        box=arrange(QVBoxLayout,view,(0,11,0,0),8)
        models=list(dict.fromkeys(r['model'] for r in self.references))
        levels=[e for e in EFFORTS if any(r['effort']==e for r in self.references)]
        self.ref_model=combo(['全部模型',*models])
        self.ref_level=combo(['全部强度',*levels])
        self.ref_count=label('',MUTED,12,wrap=True)
        self.ref_all=button('打开动画库',self.open_library,'link',31)
        self.ref_list=QListWidget()
        self.ref_list.setIconSize(QSize(136,85))
        self.ref_list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.ref_list.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.ref_list.setStyleSheet("""
            QListWidget {background:#10151d;border:0;outline:none;}
            QListWidget::item {background:#18212c;border:1px solid #2b3644;border-radius:9px;
                padding:7px;margin:2px 0;color:#d4dfea;font-size:13px;}
            QListWidget::item:hover {border-color:#647d92;}
            QListWidget::item:selected {background:#163632;color:#9bf1d7;border:1px solid #52bca3;}
        """)
        self.ref_anchor=label('',MINT,13,True,wrap=True)
        self.ref_other=combo([])
        self.ref_other.setMaxVisibleItems(12)
        self.ref_open=button('打开作品',self.open_reference,'go')
        self.ref_original=button('打开原作',lambda:open_original(self,self.active_reference()),'link')
        self.ref_test=button('新测一份对比',self.test_against)
        self.ref_save=button('导出报告',lambda:self.open_reference(True))
        self.ref_icons={}
        self.ref_list.currentItemChanged.connect(self.reference_changed)
        self.ref_list.itemDoubleClicked.connect(lambda item:shown(self,[self.active_reference()]))
        self.ref_other.currentIndexChanged.connect(self.comparison_changed)
        self.ref_model.currentIndexChanged.connect(self.filter_refs)
        self.ref_level.currentIndexChanged.connect(self.filter_refs)
        pack(box,row((self.ref_model,5),(self.ref_level,3),self.ref_all),
             self.ref_count,(self.ref_list,1),self.ref_anchor,
             row(label('对照作品',MUTED,12),(self.ref_other,1)),
             row(self.ref_test,1,self.ref_original,self.ref_save,self.ref_open))
        self.filter_refs()
        return view
    def active_reference(self):
        it=self.ref_list.currentItem()
        return self.references[it.data(Qt.ItemDataRole.UserRole)] if it else None
    def filter_refs(self):
        m=self.ref_model.currentText() if self.ref_model.currentIndex()>0 else ''
        e=self.ref_level.currentText() if self.ref_level.currentIndex()>0 else ''
        active=self.active_reference()
        prior=self.ref_other.currentData()
        self.ref_list.blockSignals(True)
        self.ref_list.clear()
        selected=0
        for i,r in enumerate(self.references):
            if (m and r['model']!=m) or (e and r['effort']!=e): continue
            status='实测有运动' if r['playback']==['moving'] else '脚本报错 · 保留原作'
            if r.get('attempt')==2: status+='  ·  补测'
            text='  '+refs.title(r)+'\n  '+status+'     '+measure(r['seconds'])+'\n  输出 '+number(r['output_tokens'])+'   ·   推理 '+number(r['reasoning_tokens'])
            if i not in self.ref_icons:
                if refs.preview(r).is_file():
                    pix=QPixmap(str(refs.preview(r)))
                    self.ref_icons[i]=QIcon(pix)
                    self.ref_icons[i].addPixmap(pix,QIcon.Mode.Selected)
                else:self.ref_icons[i]=self.icons[r['animated']]
            item=QListWidgetItem(self.ref_icons[i],text)
            item.setToolTip(nowstr(r['ts'])+'  ·  请求模型与强度\n'+text.strip())
            item.setData(Qt.ItemDataRole.UserRole,i)
            if r is active:selected=self.ref_list.count()
            self.ref_list.addItem(item)
        n=self.ref_list.count()
        if n:self.ref_list.setCurrentRow(selected)
        self.ref_list.blockSignals(False)
        s=f'9 个模型  ·  显示 {n} / {len(self.references)} 份  ·  强度为请求值  ·  查看不消耗额度'
        if not n:
            missing=any(x['model']==m+' / '+e for x in self.ref_data['failures'])
            s='该组合首轮与补测均未交付 HTML，已保留失败记录。' if missing else '这款模型没有该档参考作品，请切换思考强度。'
        self.ref_count.setText(s)
        self.reference_changed()
        if prior and prior[0]=='local':
            self.choose_other(prior)
    def reference_changed(self,*_):
        current=self.active_reference()
        prior=self.ref_other.currentData()
        self.ref_anchor.setText('已选    '+refs.title(current) if current else '暂无可用参考作品')
        self.ref_other.blockSignals(True)
        self.ref_other.clear()
        self.ref_other.addItem('仅查看上方选中的参考作品',None)
        for i,r in enumerate(self.records):
            if (r['kind']!='motion' or r.get('error') or r['version']!=motion_report.VERSION or
                r.get('demo') or r.get('run_id') in self.ref_ids): continue
            self.ref_other.addItem('我的  ·  '+refs.title(r)+'  ·  '+nowstr(r['ts']),('local',i))
        for i,r in enumerate(self.references):
            if r is not current:self.ref_other.addItem('参考  ·  '+refs.title(r),('ref',i))
        self.ref_other.blockSignals(False)
        if prior and prior[0]=='local':self.choose_other(prior)
        for control in (self.ref_test,self.ref_original,self.ref_save,self.ref_open,self.ref_other):
            control.setEnabled(current is not None)
        if current:self.ref_info.setText('内置参考    '+refs.title(current))
        elif self.mode.currentIndex()==2:self.mode.setCurrentIndex(1)
        self.comparison_changed()
    def choose_other(self,data):
        for n in range(self.ref_other.count()):
            if self.ref_other.itemData(n)==data:
                self.ref_other.setCurrentIndex(n)
                return
    def comparison_changed(self):
        self.ref_open.setText('开始盲评' if self.ref_other.currentData() else '查看报告')
    def open_reference(self,export=False):
        work=self.active_reference()
        if not work:return
        rows=[work]
        other=self.ref_other.currentData()
        if other:
            source,i=other
            rows.append((self.records if source=='local' else self.references)[i])
        shown(self,rows,export=export)
    def open_library(self):
        try:
            path=self.db.folder/'画作报告'/'内置参考动画库.html'
            path.parent.mkdir(exist_ok=True)
            html=refs.full_gallery()
            tmp=path.with_suffix('.tmp')
            tmp.write_text(html,encoding='utf8')
            tmp.replace(path)
            if not QDesktopServices.openUrl(QUrl.fromLocalFile(str(path))):
                note(self,'参考库已保存，请用浏览器打开',str(path))
        except (ValueError,OSError) as exc: note(self,'无法打开参考库',str(exc))
    def test_against(self):
        r=self.active_reference()
        if not r:return
        self.models[1].setCurrentText(r['model'])
        self.levels[1].setCurrentText(r['effort'])
        self.mode.setCurrentIndex(2)
        self.tabs.setCurrentIndex(self.new_index)
    def pick_local(self):
        rows=self.selection()
        if len(rows)!=1:return
        r=rows[0]
        self.ref_model.setCurrentIndex(0)
        self.ref_level.setCurrentIndex(0)
        chosen=next((i for i,x in enumerate(self.references) if x['run_id']==r.get('reference_run_id')),None)
        if chosen is None:
            chosen=next((i for i,x in enumerate(self.references) if (x['model'],x['effort'])==(r['model'],r['effort'])),0)
        self.ref_list.setCurrentRow(chosen)
        self.choose_other(('local',self.records.index(r)))
        self.tabs.setCurrentIndex(self.ref_index)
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
        self.export=button('导出报告',lambda:self.open_html(True))
        self.source=button('查看原文',self.view_source,'link')
        self.original=button('打开原作',lambda:open_original(self,self.selection()[0]),'go')
        self.original.setToolTip('在默认浏览器中直接打开模型生成的 HTML')
        self.save_original=button('另存原作',self.export_original,'link')
        self.svg=button('保存 SVG',self.save_svg)
        self.compare_local=button('与参考对比',self.pick_local)
        self.query=''
        self.limit=30
        self.focus=focus
        self.more=button('加载更多',self.extend,'link',24)
        pack(root,row((self.search,1),button('导入 HTML',self.import_html,'link',26)),row(label('双击打开原作，单选查看原文，选两份同题作品对比。',DIM,12),1,self.more),
             (self.items,1),row((self.details,1),self.save_original),
             row(self.svg,self.source,self.compare_local,1,self.export,self.open,self.original))
        self.search.textChanged.connect(self.filter)
        self.items.itemSelectionChanged.connect(self.change_selection)
        self.items.itemDoubleClicked.connect(self.activate_item)
        self.fill()
        return box
    def activate_item(self,item):
        r=self.records[item.data(Qt.ItemDataRole.UserRole)]
        if r.get('error'): return source_view.show_source(self,r,self.db.original(r['id']))
        if r['kind']=='motion': return open_original(self,r)
        shown(self,[r])
    def view_source(self):
        rows=self.selection()
        if len(rows)==1:
            r=rows[0]
            source_view.show_source(self,r,self.db.original(r['id']))
    def export_original(self):
        rows=self.selection()
        if len(rows)!=1 or rows[0]['kind']!='motion' or rows[0].get('error'): return
        r=rows[0]
        name,_=QFileDialog.getSaveFileName(self,'另存原作 HTML',f"Pelican-{r['id']}.html",'HTML (*.html *.htm)')
        if not name: return
        path=Path(name)
        if path.suffix.lower() not in ('.html','.htm'): path=Path(name+'.html')
        try: path.write_bytes(self.db.artwork(r['id']).encode('utf8'))
        except (OSError,ValueError) as exc: note(self,'无法保存原作',str(exc))
    def filter(self,value):
        self.query=value.strip().casefold()
        self.limit=30
        self.focus=None
        self.fill()
    def import_html(self):
        import sys
        base=Path(sys.executable).parent if getattr(sys,'frozen',False) else pelican.ROOT/'release'
        file,_=QFileDialog.getOpenFileName(self,'导入本地作品或参考图库',str(base),'HTML (*.html *.htm)')
        if not file: return
        try:
            path=Path(file)
            if path.stat().st_size>64_000_000: raise ValueError('文件不能超过 64 MB。')
            html=path.read_text(encoding='utf-8-sig')
            try:
                count=motion_report.import_report(self.db,html)
            except ValueError:
                try: count=pelican.import_report(self.db,html)
                except ValueError:
                    raise ValueError('请导入 Sentinel 的动画或静态作品报告。离线演示及校验失败的文件不能导入。') from None
        except (OSError,ValueError) as exc:
            return note(self,'未能导入',str(exc))
        self.items.clear()
        self.ref_other.setCurrentIndex(0)
        self.records=artworks(self.db)
        self.tabs.setTabText(self.history_index,f'历史作品  {len(self.records)}')
        self.reference_changed()
        self.search.clear()
        self.filter('')
        if self.app.tab==1: self.app.history.refresh()
        self.details.setText(f'新导入 {count} 份作品。已跳过重复记录，可与本机生成的同题作品对比。')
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
            fmt='旧版静态' if r['kind']=='visual' else ('动画' if r.get('animated') else '未检测到动画')
            if r.get('playback') and r['playback']!=['moving']: fmt='播放待核验'
            if r.get('error'): fmt='仅存原文' if r.get('has_original') else '旧版未保存'
            info=f"{time}   ·   {measure(r['seconds'])}   ·   {fmt}   ·   {r['version']}"+('  ·  补测' if r.get('attempt')==2 else '')
            usage='输入 '+number(r.get('input_tokens'))+'    输出 '+number(r.get('output_tokens'))+'    推理 '+number(r.get('reasoning_tokens'))
            src=f"{r['source']} / {r['provider']}    ·    CLI 返回 {r.get('reported') or '未提供'} / {r.get('reported_effort') or '未提供'}"
            text='\n'.join([name,info,usage,src])
            if self.query not in text.casefold(): continue
            selected=(r['id'] in keep or self.focus and (self.focus['id']==r['id'] or
                    (self.focus.get('pair') and self.focus['pair']==r.get('pair') and
                     not self.focus.get('error') and not r.get('error'))))
            if self.items.count()>=self.limit and not selected:
                more=True
                continue
            item=QListWidgetItem(text)
            item.setData(Qt.ItemDataRole.UserRole,i)
            item.setToolTip(text)
            if r['kind']=='motion':
                item.setIcon(self.icons[bool(r.get('animated'))])
            else:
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
        self.open.setEnabled(compatible(rows))
        self.export.setEnabled(compatible(rows))
        single=n==1 and rows[0]['kind']=='motion'
        playable=bool(single and not rows[0].get('error'))
        self.original.setVisible(playable)
        self.original.setEnabled(playable)
        self.save_original.setVisible(playable)
        can_read=bool(single and (rows[0].get('has_original') or rows[0].get('error')))
        self.source.setVisible(can_read)
        self.source.setEnabled(can_read)
        self.source.setText('查看原文' if single and rows[0].get('has_original') else '查看原因')
        self.svg.setEnabled(n==1 and rows[0]['kind']=='visual')
        self.svg.setVisible(self.svg.isEnabled())
        self.compare_local.setEnabled(playable and rows[0]['version']==motion_report.VERSION
                  and not rows[0].get('demo') and rows[0].get('run_id') not in self.ref_ids)
        self.compare_local.setVisible(playable)
        self.open.setText('对比 HTML' if n==2 else '查看报告')
        if n>2: msg='一次最多对比两份，请取消多余的选择。'
        elif single and rows[0].get('error'): msg=rows[0]['error']
        elif any(r.get('error') for r in rows): msg='其中一份未提取到 HTML。可单独选择它查看原因。'
        elif n==2 and not compatible(rows): msg='这两份作品的题面不同。请选择两份动画，或两幅旧版静态图。'
        elif n:
            msg='\n'.join(f"#{r['id']}   {r['model']}   /   {r.get('effort') or '默认'}    ·    {nowstr(r['ts'])}" for r in rows)
        elif self.records: msg='选择两份同一题面的作品即可对比，不会发起新请求。'
        else: msg='还没有作品。先在新建测试中生成动画，或打开右上角的离线示例。'
        self.details.setText(msg)
    def open_html(self,export=False):
        shown(self,self.selection(),export=export)
    def save_svg(self):
        rows=self.selection()
        if len(rows)!=1 or rows[0]['kind']!='visual': return
        r=rows[0]
        name,_=QFileDialog.getSaveFileName(self,'保存作品',f"鹈鹕-{r['id']}.svg",'SVG (*.svg)')
        if name:
            try: Path(name).write_text(pelican.sanitize(self.db.artwork(r['id'])),encoding='utf8')
            except (OSError,ValueError) as exc: note(self,'无法保存',str(exc))

def open_studio(app,history=False,focus=None,references=False):
    if app.busy: return app.message('请等待当前任务完成',AMBER)
    if not app.isVisible() or app.ismini: app.show_full()
    dlg=Studio(app,history,focus,references)
    accepted=dlg.exec()
    targets=dlg.targets
    reference=dlg.ref_selected
    dlg.deleteLater()
    if accepted and targets:
        app.request('motion',targets[0],artists=targets,reference=reference)
