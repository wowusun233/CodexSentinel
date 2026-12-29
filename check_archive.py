"""Offline end-to-end test for raw replies, playable files and the report entry point.

No generated content is executed. The CLI, browser and source dialog are replaced
before importing the Qt entry points. Every file is scoped to a temporary profile.
"""
import base64
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import time
from unittest.mock import patch
from uuid import uuid4

from PySide6.QtCore import QTimer, Qt
from PySide6.QtWidgets import QApplication

from design import STYLE
import ledger


# The reference to a non-resolvable script and the inline animation exercise a
# previously rejected but otherwise complete HTML response. Never open this URL.
HTML = """<!doctype html>
<html lang="zh-CN">
<head><meta charset="utf-8"><title>骑行 🪶</title>
<script src="https://example.invalid/fixture.js"></script></head>
<body><svg viewBox="0 0 120 90"><circle id="wheel" cx="36" cy="50" r="22"/></svg>
<script>
const wheel = document.getElementById("wheel");
function ride(t) {
    wheel.setAttribute("cx", 36 + 7 * Math.sin(t / 230));
    requestAnimationFrame(ride);
}
requestAnimationFrame(ride);
</script></body></html>"""
FENCE = chr(96) * 3
REPLIES = {
    'low': '  以下是骑行动画 🪶\r\n' + FENCE + 'html\r\n' + HTML + '\r\n' + FENCE + '\r\n说明文字。\r\n',
    'ultra': '  我会先绘制鹈鹕与自行车。\r\n接下来安排骑行动作。🪶  \r\n',
}
PROMPT = '创建一个 HTML，内容是: SVG 绘制一个鹈鹕骑自行车的 2D 动画。'


def main():
    qt=QApplication([])
    qt.setStyle('Fusion')
    qt.setStyleSheet(STYLE)
    qt.setQuitOnLastWindowClosed(False)
    errors=[]
    calls=[]

    def fake_cli(exe,model,effort,prompt,cancel,on_model,diag):
        assert exe=='offline' and prompt==PROMPT
        calls.append((model,effort))
        diag.update(run_id='sentinel-fixture-'+uuid4().hex,initial_entries=0,
                    artifact_source='reply',reported_effort=effort,
                    input_tokens=111,output_tokens=234,reasoning_tokens=40)
        on_model('offline-fixture')
        return REPLIES[effort]

    def hook(ty,exc,tb):
        errors.append(exc)
        sys.__excepthook__(ty,exc,tb)

    # Fail clearly if a new prompt would otherwise block the unattended test.
    def close_unexpected_modal():
        dialog=qt.activeModalWidget()
        if dialog:
            errors.append(AssertionError('Unexpected modal: '+dialog.windowTitle()))
            dialog.close()

    def check_source(spy,record):
        spy.assert_called_once()
        args=spy.call_args.args
        displayed=args[1] if len(args)>1 else spy.call_args.kwargs['record']
        raw=args[2] if len(args)>2 else spy.call_args.kwargs['raw']
        assert displayed['id']==record['id'] and raw==REPLIES[record['effort']]
        spy.reset_mock()

    def opened_file(browser,folder):
        browser.assert_called_once()
        url=browser.call_args.args[0]
        assert url.isLocalFile(),url
        path=Path(url.toLocalFile()).resolve()
        assert path.is_relative_to(Path(folder).resolve()) and path.suffix.lower()=='.html',path
        browser.reset_mock()
        return path

    timer=QTimer()
    timer.timeout.connect(close_unexpected_modal)
    timer.start(150)
    with (TemporaryDirectory() as folder,
          patch('sys.excepthook',side_effect=hook),
          patch('source_view.show_source',return_value=1) as source,
          patch('subprocess.Popen',side_effect=AssertionError('Unexpected subprocess')) as launch,
          patch('os.startfile',side_effect=AssertionError('Unexpected file launch'),create=True) as start,
          patch('motion_cli.generate',side_effect=fake_cli),
          patch('app.note',return_value=True),
          patch('app.client.find_cli',return_value='offline'),
          patch('visual_ui.note',side_effect=AssertionError('Unexpected gallery warning')),
          patch('visual_ui.QDesktopServices.openUrl',return_value=True) as browser):
        import app,visual_ui
        from check_visual import payload
        w=app.Window(folder,testing=True)
        w.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen)
        w.cfg.update(model='gpt-6.3-astra',effort='ultra',notify=False)
        w.show()
        qt.processEvents()
        try:
            targets=[dict(w.target(),effort=level,provider='openai') for level in REPLIES]
            w.request('motion',targets[0],artists=targets)
            deadline=time.monotonic()+20
            while w.busy and not errors and time.monotonic()<deadline:
                qt.processEvents()
                time.sleep(.02)
            qt.processEvents()
            assert not errors and not w.busy,errors
            assert calls==[(r['model'],r['effort']) for r in targets],calls
            assert len(w.db.rows)==w.db.used()==2
            rows={r['effort']:r for r in w.db.rows}
            good,bad=rows['low'],rows['ultra']
            assert not good.get('error') and bad.get('error')
            assert good.get('pair') and good['pair']==bad.get('pair')
            assert good['run_id']!=bad['run_id']
            check_source(source,bad)
            for level,record in rows.items():
                assert record['kind']=='motion'
                assert w.db.original(record['id'])==REPLIES[level]
            assert w.db.artwork(good['id'])==HTML
            browser.reset_mock()

            for record in (good,bad):
                history=visual_ui.Studio(w,True,focus=record)
                history.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen)
                history.show()
                qt.processEvents()
                try:
                    assert history.tabs.currentIndex()==history.history_index
                    # The history view may preselect both members of a pair.
                    assert any(x['id']==record['id'] for x in history.selection())
                    for n in range(history.items.count()):
                        item=history.items.item(n)
                        index=item.data(Qt.ItemDataRole.UserRole)
                        item.setSelected(history.records[index]['id']==record['id'])
                    qt.processEvents()
                    assert [x['id'] for x in history.selection()]==[record['id']]
                    assert history.source.isEnabled() and history.source.isVisible()
                    history.source.click()
                    check_source(source,record)
                    browser.assert_not_called()
                    if record is good:
                        assert history.original.isEnabled() and history.original.isVisible()
                        history.original.click()
                        direct=opened_file(browser,folder)
                        assert direct.read_bytes()==HTML.encode('utf8')
                        exported=Path(folder)/'copy.html'
                        with patch('visual_ui.QFileDialog.getSaveFileName',return_value=(str(exported),'HTML')):
                            history.save_original.click()
                        assert exported.read_bytes()==direct.read_bytes()
                        assert history.open.isEnabled() and history.open.isVisible()
                        history.open.click()
                        report=opened_file(browser,folder)
                        assert report!=direct and direct.read_bytes()==HTML.encode('utf8')
                        works=payload(report.read_text(encoding='utf8'))['works']
                        assert len(works)==1 and works[0]['effort']=='low'
                        assert base64.b64decode(works[0]['source64'])==HTML.encode('utf8')
                    else:
                        assert not history.open.isEnabled()
                        assert not (history.original.isVisible() and history.original.isEnabled())
                        history.open.click()
                        browser.assert_not_called()
                    assert not errors,errors
                finally:
                    history.hide()
            assert w.db.used()==len(w.db.rows)==len(calls)==2
            w.request('motion',targets[0],artists=[targets[0]])
            deadline=time.monotonic()+20
            while w.busy and not errors and time.monotonic()<deadline:
                qt.processEvents()
                time.sleep(.02)
            assert not errors and not w.busy,errors
            assert opened_file(browser,folder).read_bytes()==HTML.encode('utf8')
            assert w.db.used()==len(w.db.rows)==len(calls)==3
            launch.assert_not_called()
            start.assert_not_called()
        finally:
            timer.stop()
            w.hide()
            w.db.db.close()
        reopened=ledger.Ledger(folder)
        try:
            assert reopened.used()==len(reopened.rows)==3
            for r in reopened.rows:
                assert reopened.original(r['id'])==REPLIES[r['effort']]
            assert reopened.artwork(good['id'])==HTML
        finally:
            reopened.db.close()
        assert not errors,errors
    print('PASS paired and single mock runs, failed delivery source, raw HTML launch and export, comparison report, history, quota and persistence')


if __name__=='__main__':
    main()
