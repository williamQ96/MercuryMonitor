import contextlib
import io
import json
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import collector
with patch.dict(sys.modules,{'pwd':object()}):
    import snapshot
from feed import Feed
from monitor import QApplication,Panel,QSettings,Qt,level,GREEN,AMBER,RED
from PySide6.QtTest import QTest


def frame():
    rows=[["2","u2","H200","0","100","2048","35","88","600"],
          ["0","u0","H200","N/A","16","2048","35","88","600"],
          ["3","u3","H200","75","1030","2048","41","180","600"],
          ["1","u1","H200","95","512","2048","41","180","600"]]
    apps=[["u3","81234","230"],["u3","81235","800"],["u1","31456","500"]]
    with patch.object(snapshot.os,"getuid",return_value=123,create=True), patch.object(snapshot.os,"geteuid",return_value=123,create=True), \
         patch.object(snapshot,"rows",side_effect=[rows,apps]):
        return snapshot.collect()


class Tests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app=QApplication.instance() or QApplication([])

    def test_gpu_index_and_uuid(self):
        cards=frame()["cards"]
        self.assertEqual([c["index"] for c in cards],[0,1,2,3])
        self.assertEqual([p["pid"] for p in cards[3]["procs"]],[81235,81234])
        self.assertEqual(cards[2]["procs"],[])
        self.assertIsNone(cards[0]["usage"])
        self.assertEqual(cards[2]["usage"],0)
        self.assertEqual([level(x) for x in (15,75,99)],[GREEN,AMBER,RED])

    def test_pin_and_local_failure(self):
        collector.pinned(Path(snapshot.__file__).resolve(),collector.READER_PIN)
        out,err=io.StringIO(),io.StringIO()
        with patch.object(sys,"argv",["collector","bad"]),contextlib.redirect_stdout(out),contextlib.redirect_stderr(err):
            self.assertEqual(collector.main(),2)
        self.assertEqual(json.loads(out.getvalue())["stage"],"local")
        self.assertIn("LOCAL_PIN_OR_SETUP",err.getvalue())

    def test_stale_retained_auth_hold(self):
        feed=Feed()
        feed.cards=frame()["cards"]
        feed.received=0
        feed.failed("身份验证暂停",True)
        with patch.object(feed,"poll") as poll:
            feed.due=0
            feed.check()
            poll.assert_not_called()
        self.assertTrue(feed.stale())
        self.assertEqual(len(feed.cards),4)
        feed.close()

    def test_controls(self):
        with TemporaryDirectory() as tmp:
            feed=Feed()
            feed.cards=frame()["cards"]
            feed.received=__import__("time").monotonic()
            panel=Panel(feed,QSettings(str(Path(tmp)/"temp.ini"),QSettings.IniFormat),True)
            panel.setAttribute(Qt.WA_DontShowOnScreen)
            panel.show()
            QTest.qWait(50)
            panel.options()
            for name in ["gpu3","fold","gpu1"]:
                panel.grab()
                QTest.mouseClick(panel,Qt.LeftButton,pos=panel.areas[name][0].center().toPoint())
            self.assertEqual(panel.opened,{1,3})
            self.assertFalse(panel.compact)
            panel.mode_action.trigger()
            self.assertTrue(panel.compact)
            panel.pin_action.trigger()
            self.assertFalse(panel.pinned)
            panel.hide()
            panel.deleteLater()
            feed.close()
