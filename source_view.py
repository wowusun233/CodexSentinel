"""Inspect model output without interpreting HTML. Clipboard and export use the original string."""
from array import array
from bisect import bisect_right
import os
from pathlib import Path
import re

from PySide6.QtCore import Qt,QTimer,QMimeData,QIODevice,QSaveFile
from PySide6.QtGui import QColor,QPainter,QTextCursor,QTextFormat
from PySide6.QtWidgets import (QApplication,QDialog,QFileDialog,QPlainTextEdit,
                               QSpinBox,QTextEdit,QVBoxLayout,QWidget)
from design import AMBER,DIM,MINT,MUTED,RED,TEXT,arrange,button,card,label,pack,row,tint


class _Index:
    """Offsets in the original, in Python code points. No display line break enters a copy."""
    def __init__(self,raw):
        self.raw=raw
        self.lines=array('I',[0])
        self.parts=array('I',[0])
        self.pages=[0]
        for match in re.finditer(r'\r\n|\r|\n',raw):
            if match.start()-self.lines[-1]>2048:
                self.parts.extend(range(self.lines[-1]+2048,match.start(),2048))
            self.lines.append(match.end())
            self.parts.append(match.end())
        self.parts.extend(range(self.lines[-1]+2048,len(raw),2048))
        # Bound both layout cost (very long lines) and block count (many tiny lines).
        while self.pages[-1]<len(self.parts):
            a=self.pages[-1]
            self.pages.append(min(a+1000,bisect_right(self.parts,self.parts[a]+62000)))

    def end(self,i):
        if i+1==len(self.parts): return len(self.raw)
        j=self.parts[i+1]
        if self.raw[j-1]=='\n': j-=1
        if j>0 and self.raw[j-1]=='\r': j-=1
        return j

    def target(self,line,col):
        if type(line)!=int or not 1<=line<=len(self.lines):
            return None,None
        first=self.lines[line-1]
        last=bisect_right(self.parts,self.lines[line])-2 if line<len(self.lines) else len(self.parts)-1
        if type(col)!=int or not 1<=col<=self.end(last)-first+1:
            return first,None
        return first+col-1,col


class _Gutter(QWidget):
    def paintEvent(self,event):
        ed=self.parent()
        p=QPainter(self)
        p.fillRect(self.rect(),QColor('#121b26'))
        p.setFont(ed.font())
        b=ed.firstVisibleBlock()
        while b.isValid():
            top=round(ed.blockBoundingGeometry(b).translated(ed.contentOffset()).top())
            if top>event.rect().bottom(): break
            i=ed.start+b.blockNumber()
            if i>=len(ed.index.parts): break
            raw_pos=ed.index.parts[i]
            line=bisect_right(ed.index.lines,raw_pos)
            text=str(line) if ed.index.lines[line-1]==raw_pos else '↳'
            p.setPen(QColor(AMBER if i==ed.mark else DIM))
            p.drawText(0,top,self.width()-9,ed.fontMetrics().height(),
                       Qt.AlignmentFlag.AlignRight|Qt.AlignmentFlag.AlignVCenter,text)
            b=b.next()
        p.end()


class _Editor(QPlainTextEdit):
    def __init__(self,index):
        super().__init__()
        self.index=index
        self.start=0
        self.mark=None
        self.gutter=_Gutter(self)
        self.updateRequest.connect(lambda *_:self.gutter.update())
        self.setReadOnly(True)
        self.setUndoRedoEnabled(False)
        self.setAcceptDrops(False)
        self.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
        self.setAccessibleName('原始回复，纯文本只读')
        self.set_size(14)

    def set_size(self,n):
        self.pixels=min(24,max(11,n))
        self.setStyleSheet("QPlainTextEdit{font-family:Consolas,'Microsoft YaHei UI';font-size:"
                           +str(self.pixels)+"px;padding:2px;}")
        self.ensurePolished()
        fm=self.fontMetrics()
        self.setTabStopDistance(fm.horizontalAdvance(' ')*4)
        self.margin=fm.horizontalAdvance('0')*max(3,len(str(len(self.index.lines))))+18
        self.setViewportMargins(self.margin,0,0,0)
        self.fit_gutter()

    def fit_gutter(self):
        rect=self.viewport().geometry()
        self.gutter.setGeometry(rect.x()-self.margin,rect.y(),self.margin,rect.height())
        self.gutter.update()

    def resizeEvent(self,event):
        super().resizeEvent(event)
        if hasattr(self,'margin'): self.fit_gutter()

    def offset(self,pos):
        block=self.document().findBlock(pos)
        if not block.isValid(): return len(self.index.raw)
        # QTextCursor counts UTF-16 units, unlike Python indexing.
        units=pos-block.position()
        prefix=block.text().encode('utf-16-le')[:2*units].decode('utf-16-le','ignore')
        return self.index.parts[self.start+block.blockNumber()]+len(prefix)

    def createMimeDataFromSelection(self):
        cur=self.textCursor()
        data=QMimeData()
        data.setText(self.index.raw[self.offset(cur.selectionStart()):self.offset(cur.selectionEnd())])
        return data

    def load(self,page,part):
        idx=self.index
        self.start,end=idx.pages[page-1:page+1]
        self.mark=part if part is not None and self.start<=part<end else None
        self.setExtraSelections([])
        lines=(idx.raw[idx.parts[i]:idx.end(i)] for i in range(self.start,end))
        # Keep Qt-only paragraph separators and object markers from creating bogus blocks.
        self.setPlainText('\n'.join(lines).translate(str.maketrans(
            '\x00\u2028\u2029\ufdd0\ufdd1\ufeff','␀↵¶���')))
        self.horizontalScrollBar().setValue(0)
        self.gutter.update()

    def locate(self,pos,exact_column):
        if self.mark is None: return
        block=self.document().findBlockByNumber(self.mark-self.start)
        cur=QTextCursor(block)
        prefix=self.index.raw[self.index.parts[self.mark]:pos]
        cur.setPosition(block.position()+len(prefix.encode('utf-16-le'))//2)
        line=QTextEdit.ExtraSelection()
        line.cursor=QTextCursor(cur)
        line.format.setProperty(QTextFormat.Property.FullWidthSelection,True)
        line.format.setBackground(QColor('#47352a'))
        marks=[line]
        if exact_column and not cur.atBlockEnd():
            token=QTextEdit.ExtraSelection()
            token.cursor=QTextCursor(cur)
            token.cursor.movePosition(QTextCursor.MoveOperation.NextCharacter,QTextCursor.MoveMode.KeepAnchor)
            token.format.setBackground(QColor(AMBER))
            token.format.setForeground(QColor('#17202e'))
            marks.append(token)
        self.setExtraSelections(marks)
        self.setTextCursor(cur)
        self.centerCursor()
        self.ensureCursorVisible()


class SourceDialog(QDialog):
    def __init__(self,parent,record,raw):
        super().__init__(parent)
        self.raw=raw if isinstance(raw,str) else ''
        self.index=_Index(self.raw)
        diag=record.get('diagnostic')
        if not isinstance(diag,dict): diag={}
        self.line=diag.get('line')
        self.target,self.column=self.index.target(self.line,diag.get('column'))
        self.part=None if self.target is None else bisect_right(self.index.parts,self.target)-1
        self.setWindowTitle('Codex Sentinel  ·  查看原始回复')
        area=self.screen().availableGeometry()
        self.setMinimumSize(min(520,area.width()-14),min(430,area.height()-60))
        self.resize(min(886,area.width()-20),min(671,area.height()-68))
        self.setSizeGripEnabled(True)

        def text(v,n=120):
            v=' '.join(str(v or '').split())
            return v if len(v)<=n else v[:n]+'…'

        model=text(record.get('model'),80) or '模型未记录'
        effort=text(record.get('effort'),24) or '默认'
        failed=bool(record.get('error') or diag.get('rule'))
        reason=text(diag.get('message') or record.get('error'),460)
        rule=text(diag.get('rule'),80)
        tone=AMBER if failed or not self.raw else MINT
        heading=rule or ('生成未完成' if failed else '原始内容')
        if not reason and self.raw:
            reason='这里显示模型返回的完整文本。可复制选段或将全文导出为 UTF-8 文本。'
        layout=arrange(QVBoxLayout,self,19,10)
        pack(layout,row(label('原始回复',TEXT,18,True),1,
                        (label(model,MINT,13,True,wrap=True),1),label('请求强度  '+effort,MUTED,13)))
        panel,inside=card(13,7)
        where=''
        if self.target is not None and self.raw:
            where=f'第 {self.line:,} 行'
            if self.column is not None: where+=f'  ·  第 {self.column:,} 列'
        self.jump=button('回到标记',self.go_to_mark,'link',27)
        self.jump.setEnabled(bool(where))
        self.jump.setVisible(bool(where))
        pack(inside,row((label(heading,tone,14,True,wrap=True),1),label(where,AMBER,12,True),self.jump))
        if reason:
            reason_label=label(reason,TEXT,13,wrap=True)
            reason_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            pack(inside,reason_label)
        if not self.raw:
            pack(inside,label('此记录中没有原文，无法还原具体位置。旧版未保存回复，或 CLI 未返回内容时，均可能出现这种情况。',MUTED,13,wrap=True))
        elif failed and self.target is None:
            pack(inside,label('未提供可定位的行列，请在原文中核对。',MUTED,12))
        layout.addWidget(panel)

        self.editor=_Editor(self.index)
        self.page=QSpinBox()
        self.page.setRange(1,len(self.index.pages)-1)
        self.page.setKeyboardTracking(False)
        self.page.setSuffix(f' / {self.page.maximum()} 页')
        self.page.valueChanged.connect(self.load_page)
        self.prev=button('上一页',self.page.stepDown,'link',27)
        self.next=button('下一页',self.page.stepUp,'link',27)
        self.prev.setVisible(self.page.maximum()>1)
        self.next.setVisible(self.page.maximum()>1)
        self.page.setVisible(self.page.maximum()>1)
        self.pos=label('',DIM,12)
        self.zoom_out=button('A−',lambda:self.editor.set_size(self.editor.pixels-1),'link',27)
        self.zoom_in=button('A＋',lambda:self.editor.set_size(self.editor.pixels+1),'link',27)
        self.zoom_in.setToolTip('放大文字')
        self.zoom_out.setToolTip('缩小文字')
        if self.raw:
            pack(layout,row(self.pos,1,self.prev,self.page,self.next,self.zoom_out,self.zoom_in))
        self.editor.setVisible(bool(self.raw))
        layout.addWidget(self.editor,1)
        self.copy_selection=button('复制选中',self.copy_part)
        self.copy_selection.setEnabled(False)
        self.copy_all=button('复制全文',self.copy_full)
        self.export_button=button('导出 .txt',self.export,'go')
        self.export_button.setEnabled(bool(self.raw))
        self.copy_all.setEnabled(bool(self.raw))
        self.editor.copyAvailable.connect(self.copy_selection.setEnabled)
        self.editor.cursorPositionChanged.connect(self.cursor_changed)
        self.hint=label('',MUTED,12,wrap=True)
        if self.raw:
            tip=f'共 {len(self.raw):,} 个字符，{len(self.index.lines):,} 行。'
            if len(self.index.parts)>len(self.index.lines): tip+='↳ 表示同一行的续段。'
            if self.page.maximum()>1: tip+='复制全文和导出包含所有页。'
            self.hint.setText(tip+'仅按纯文本查看。')
        else:
            layout.addStretch()
        pack(layout,self.hint,row(self.copy_selection,self.copy_all,1,button('关闭',self.reject),self.export_button))
        if self.part is not None:
            self.go_to_mark()
        else:
            self.load_page(1)

    def showEvent(self,event):
        super().showEvent(event)
        if self.part is not None: QTimer.singleShot(0,self.go_to_mark)

    def cursor_changed(self):
        pos=self.editor.offset(self.editor.textCursor().position())
        line=bisect_right(self.index.lines,pos)
        column=pos-self.index.lines[line-1]+1
        self.pos.setText(f'行 {line:,}   列 {column:,}')

    def load_page(self,page):
        self.prev.setEnabled(page>1)
        self.next.setEnabled(page<self.page.maximum())
        self.editor.load(page,self.part)
        if self.editor.mark is not None:
            self.editor.locate(self.target,self.column is not None)
        self.cursor_changed()

    def go_to_mark(self):
        if self.part is None: return
        page=bisect_right(self.index.pages,self.part)
        if self.page.value()==page and self.editor.mark is None:
            self.load_page(page)
        self.page.setValue(page)
        self.editor.locate(self.target,self.column is not None)
        self.editor.setFocus()

    def notify(self,message,tone=MINT):
        tint(self.hint,tone,12).setText(message)

    def copy_part(self):
        if self.editor.textCursor().hasSelection():
            self.editor.copy()
            self.notify('已复制选中的原文。')

    def copy_full(self):
        if self.raw:
            QApplication.clipboard().setText(self.raw)
            self.notify(f'已复制全部 {len(self.raw):,} 个字符。')

    def export(self):
        if not self.raw: return
        name,_=QFileDialog.getSaveFileName(self,'导出完整回复','Codex-response.txt','UTF-8 纯文本 (*.txt)')
        if not name: return
        path=Path(name)
        try:
            if (path.suffix.lower()!='.txt' or ':' in path.name or path.is_symlink()
                    or (hasattr(os.path,'isreserved') and os.path.isreserved(path.name))):
                self.notify('请使用普通 .txt 文件名。',AMBER)
                return
            # No QTextDocument conversion or text-mode newline translation.
            data=self.raw.encode('utf8')
            output=QSaveFile(str(path))
            if not output.open(QIODevice.OpenModeFlag.WriteOnly): raise OSError
            if output.write(data)!=len(data):
                output.cancelWriting()
                raise OSError
            if not output.commit(): raise OSError
            self.notify(f'已导出全部 {len(data):,} 字节，UTF-8 纯文本。')
        except (OSError,UnicodeError):
            self.notify('导出未完成，请检查目标文件、写入权限与文本编码。',RED)


def show_source(parent,record,raw):
    dialog=SourceDialog(parent,record,raw)
    try: return dialog.exec()
    finally: dialog.deleteLater()
