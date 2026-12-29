"""Off-line Qt regression, no clipboard writes, model calls or user data."""
import os
import tempfile
from pathlib import Path
from unittest.mock import patch
os.environ.setdefault("QT_QPA_PLATFORM","offscreen")
from PySide6.QtWidgets import QApplication,QFileDialog,QLabel
from PySide6.QtCore import Qt,QTimer
from PySide6.QtGui import QTextCursor
from design import STYLE
from source_view import SourceDialog,show_source


def main():
    app=QApplication([])
    app.setStyle('Fusion')
    app.setStyleSheet(STYLE)
    app.setQuitOnLastWindowClosed(False)
    tag='<img src="https://example.invalid/image"><script>alert(1)</script>'
    raw='这是回复\r\n\u0060\u0060\u0060html\r\n🪶喙'+tag+'\r\n\u0060\u0060\u0060\r\n'
    rec=dict(model='gpt-6.3-astra',effort='ultra',error='未提取到 HTML',
             diagnostic=dict(rule='文档不完整',line=3,column=3,message='缺少完整的 HTML 文档。'))
    d=SourceDialog(None,rec,raw)
    d.show()
    app.processEvents()
    assert d.editor.isReadOnly() and tag in d.editor.toPlainText()
    assert all(x.textFormat()==Qt.TextFormat.PlainText for x in d.findChildren(QLabel))
    cur=d.editor.textCursor()
    assert cur.blockNumber()==2 and cur.positionInBlock()==3
    assert len(d.editor.extraSelections())==2
    cur.movePosition(QTextCursor.MoveOperation.NextCharacter,QTextCursor.MoveMode.KeepAnchor)
    d.editor.setTextCursor(cur)
    mime=d.editor.createMimeDataFromSelection()
    assert mime.text()=='<' and not mime.hasHtml()
    d.editor.selectAll()
    assert d.editor.createMimeDataFromSelection().text()==raw
    d.jump.click()
    assert d.editor.textCursor().blockNumber()==2
    d.hide()
    giant='😀'+'z'*200003
    big='\n'*2000+giant+tag+'\r\n'+'\r\n'*3000
    rec['diagnostic'].update(line=2001,column=len(giant)+1)
    large=SourceDialog(None,rec,big)
    large.show()
    app.processEvents()
    page=large.page.value()
    assert page>1 and len(large.editor.toPlainText())<75000
    assert large.editor.offset(large.editor.textCursor().position())==len(giant)+2000
    large.page.setValue(1)
    assert not large.editor.extraSelections()
    large.jump.click()
    assert large.page.value()==page and large.editor.extraSelections()
    large.editor.selectAll()
    assert '\n' not in large.editor.createMimeDataFromSelection().text().split(tag)[0]
    with tempfile.TemporaryDirectory() as folder:
        path=Path(folder)/'r.txt'
        with patch.object(QFileDialog,'getSaveFileName',return_value=(str(path),'TXT')):
            large.export_button.click()
        assert path.read_bytes()==big.encode('utf8')
        for name in ('r.html','page.exe','page.exe:report.txt'):
            path=Path(folder)/name
            with patch.object(QFileDialog,'getSaveFileName',return_value=(str(path),'TXT')):
                large.export_button.click()
            assert not path.exists()
    large.hide()
    old=SourceDialog(None,dict(error='先前测试失败'),None)
    assert not old.export_button.isEnabled() and not old.jump.isEnabled()
    assert any('旧版' in label.text() for label in old.findChildren(QLabel))
    ok=SourceDialog(None,dict(model='offline'),'<svg/>')
    assert ok.export_button.isEnabled() and not ok.jump.isEnabled()
    QTimer.singleShot(10,lambda:app.activeModalWidget().accept())
    assert show_source(None,{},raw)==1
    print('PASS source view: literal HTML, CRLF, Unicode, paging, jump, .txt export, legacy and success')


if __name__=='__main__':
    main()
