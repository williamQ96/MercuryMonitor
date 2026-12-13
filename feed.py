"""One persistent SSH connection, only one outstanding read; no metrics written to disk."""
import json
import time
from pathlib import Path

from PySide6.QtCore import QObject, QProcess, QTimer, Signal

ROOT=Path(__file__).resolve().parent



class Feed(QObject):
    changed=Signal()
    sample=Signal(list)

    def __init__(self, interval=15):
        super().__init__()
        self.interval=interval
        self.cards=[]
        self.received=None
        self.due=0
        self.pending=False
        self.hold=False
        self.problem=""
        self.failures=0
        self.closed=False
        self.started=0
        self.process=QProcess(self)
        self.process.setWorkingDirectory(str(ROOT))
        self.process.readyReadStandardOutput.connect(self.receive)
        self.process.readyReadStandardError.connect(self.process.readAllStandardError)
        self.process.finished.connect(self.exited)
        self.process.errorOccurred.connect(self.error)
        self.timer=QTimer(self,interval=1000)
        self.timer.timeout.connect(self.check)

    def start(self):
        self.timer.start()
        self.poll()

    def age(self):
        return max(0,int(time.monotonic()-self.received)) if self.received is not None else None

    def stale(self):
        return bool(self.problem or self.received is None or self.age()>max(35,self.interval*2+5))

    def check(self):
        now=time.monotonic()
        if self.pending and now-self.started>90:
            self.failed("读取超时")
        if not self.hold and not self.pending and now>=self.due:
            self.poll()
        self.changed.emit()

    def poll(self,manual=False):
        if self.closed or self.pending or (self.hold and not manual):
            return
        if manual and time.monotonic()-self.started<3:
            return
        self.started=time.monotonic()
        self.hold=False
        self.pending=True
        self.changed.emit()
        if self.process.state()==QProcess.Running:
            if self.process.write(b"poll\n")<0:
                self.failed("连接已关闭")
        else:
            from ssh_config import launcher
            try:
                reader=launcher()
            except (OSError,ValueError,KeyError,TypeError):
                self.failed("本地连接配置校验失败",True)
                return
            if not reader:
                self.failed("请在设置中配置 SSH 连接",True)
                return
            client,script=reader
            self.process.start(str(client),["-I","-B",str(script)])

    def receive(self):
        while self.process.canReadLine():
            raw=bytes(self.process.readLine())
            if not self.pending or self.closed:
                continue
            try:
                frame=json.loads(raw)
                if "error" in frame:
                    msg={"IDENTITY_HOLD":"身份验证暂停","LOCAL_PIN_OR_SETUP":"客户端或采集器校验失败",
                         "HOST_KEY_CHANGED":"主机指纹不符","AUTH_FAILED":"请检查 SSH 凭据",
                         "PRIVATE_KEY":"私钥读取失败","DECRYPT":"请重新配置 SSH 连接",
                         "READ_UNAVAILABLE":"连接或采集失败"}.get(frame["error"],"采集失败")
                    self.failed(msg+" · "+frame["stage"],bool(frame["hold"]))
                    continue
                cards=frame["cards"]
                if [x["index"] for x in cards]!=[0,1,2,3]:
                    raise ValueError()
                for card in cards:
                    for field in ("usage","used","total","temp","watts","limit"):
                        if card[field] is not None and not isinstance(card[field],int):
                            raise ValueError()
                    if not isinstance(card["name"],str) or not isinstance(card["procs"],list):
                        raise ValueError()
                    for p in card["procs"]:
                        if not (isinstance(p["user"],str) and isinstance(p["app"],str)
                                and type(p["pid"]) is int and (p["used"] is None or type(p["used"]) is int)):
                            raise ValueError()
            except (KeyError,ValueError,TypeError):
                self.failed("数据不完整")
                return
            self.cards=cards
            self.received=time.monotonic()
            self.due=self.received+self.interval
            self.failures=0
            self.problem=""
            self.pending=False
            self.sample.emit(cards)
            self.changed.emit()

    def failed(self,message,hold=False):
        if self.closed:
            return
        self.pending=False
        self.hold=hold
        self.failures+=1
        self.problem=message
        self.due=time.monotonic()+min(300,20*2**min(4,self.failures-1))
        if self.process.state()!=QProcess.NotRunning:
            self.process.kill()  # this widget's isolated local reader only
        self.changed.emit()

    def error(self,error):
        if self.pending and error==QProcess.FailedToStart:
            self.failed("本地采集器未启动",True)

    def exited(self,*args):
        if self.closed:
            return
        self.receive()
        if self.pending or not self.problem:
            self.failed("采集连接已关闭")

    def close(self):
        self.closed=True
        self.timer.stop()
        if self.process.state()!=QProcess.NotRunning:
            self.process.write(b"quit\n")
            self.process.closeWriteChannel()
            if not self.process.waitForFinished(1200):
                self.process.kill()
                self.process.waitForFinished(1000)
