"""Local GUI smoke test. Two live reads through the same isolated connection."""
import sys
from pathlib import Path
from PySide6.QtTest import QTest
from monitor import *
app=QApplication([])
app.setStyleSheet(MENU)
target=Path(sys.argv[1])
target.mkdir(exist_ok=True)
settings=QSettings(str(target/"preview.ini"),QSettings.IniFormat)
settings.clear()
feed=Feed(5)
panel=Panel(feed,settings,True)
panel.setAttribute(Qt.WA_DontShowOnScreen)
panel.show()
panel.windowIcon().pixmap(128,128).save(str(ROOT/"Mercury.ico"))
feed.start()
try:
    for i in range(550):
        QTest.qWait(100)
        if feed.problem:raise RuntimeError(feed.problem)
        if len(panel.history[0])==1 and i<540:
            pid=feed.process.processId()
        if len(panel.history[0])>=2:
            assert pid==feed.process.processId()
            print("connected",pid,"cards",len(feed.cards),"frames",len(panel.history[0]))
            break
    else:raise RuntimeError("feed timeout")
    def snap(name):
        QTest.qWait(140)
        assert panel.grab().save(str(target/(name+".png")))
    snap("full")
    QTest.mouseClick(panel,Qt.LeftButton,pos=panel.areas["gpu3"][0].center().toPoint())
    assert panel.opened=={3}
    snap("detail")
    QTest.mouseClick(panel,Qt.LeftButton,pos=panel.areas["fold"][0].center().toPoint())
    assert panel.compact
    snap("compact")
    QTest.mouseClick(panel,Qt.LeftButton,pos=panel.areas["gpu0"][0].center().toPoint())
    assert not panel.compact
    panel.resize(414,panel.height())
    panel.set_all(True)
    snap("all")
    feed.failed("连接中断")
    snap("stale")
finally:
    feed.close()
