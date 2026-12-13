"""The host publishes only the latest display frame. LAN clients have no SSH dependency."""
import ipaddress
import json
import os
import time
from pathlib import Path
from PySide6.QtCore import QUrl
from PySide6.QtNetwork import QNetworkAccessManager, QNetworkProxy, QNetworkRequest, QNetworkReply
from feed import Feed
from lan.schema import cards

CONFIG=Path.home()/"AppData/Local/MercuryMonitor/host.json"


def endpoint(host):
    address=ipaddress.IPv4Address(host)
    if not any(address in ipaddress.ip_network(net) for net in ("192.168.0.0/16","10.0.0.0/8","172.16.0.0/12")):
        raise ValueError("a private LAN IPv4 address is required")
    return f"http://{address}:18787/monitor/status.json"


class Publisher:
    def __init__(self,feed,folder):
        self.path=Path(folder)/"mercury-monitor.json"
        self.feed=feed
        self.at=None
        self.prev=None
        self.error=False
        feed.sample.connect(self.received)
        feed.changed.connect(self.flush)

    def received(self,items):
        self.at=time.time()
        self.flush()

    def flush(self,closing=False):
        f=self.feed
        stamp=(self.at,f.interval,closing or f.stale())
        if not self.at or self.prev==stamp:
            return
        try:
            data=dict(at=self.at,interval=f.interval,stale=stamp[2],cards=cards(f.cards))
            tmp=self.path.with_suffix(".tmp")
            tmp.write_text(json.dumps(data,allow_nan=False),encoding="utf8")
            os.replace(tmp,self.path)
            self.prev=stamp
            self.error=False
        except (OSError,TypeError,ValueError,KeyError):
            self.error=True


class LanFeed(Feed):
    def __init__(self,host,interval):
        super().__init__(interval)
        self.url=QUrl(endpoint(host))
        self.host=host
        self.last=None
        self.server_stale=True
        self.source_interval=15
        self.manager=QNetworkAccessManager(self)
        self.manager.setProxy(QNetworkProxy(QNetworkProxy.NoProxy))

    def stale(self):
        return bool(self.problem or self.server_stale or self.received is None or
                    self.age()>max(35,2*max(self.interval,self.source_interval)+5))

    def poll(self,manual=False):
        if self.closed or self.pending or (manual and time.monotonic()-self.started<2):
            return
        self.started=time.monotonic()
        self.pending=True
        req=QNetworkRequest(self.url)
        req.setTransferTimeout(6000)
        req.setAttribute(QNetworkRequest.RedirectPolicyAttribute,QNetworkRequest.ManualRedirectPolicy)
        reply=self.manager.get(req)
        reply.setReadBufferSize(262145)
        reply.readyRead.connect(lambda: reply.abort() if reply.bytesAvailable()>262144 else None)
        reply.finished.connect(lambda:self.receive_lan(reply))
        self.changed.emit()

    def receive_lan(self,reply):
        reply.deleteLater()
        if self.closed:return
        try:
            if reply.error()!=QNetworkReply.NoError or reply.attribute(QNetworkRequest.HttpStatusCodeAttribute)!=200:
                raise ValueError()
            frame=json.loads(bytes(reply.readAll()))
            metrics=cards(frame["cards"])
            age=frame["age"]
            if type(age) is not int or age<0 or age>10**9 or frame["interval"] not in (5,15,30,60,120):
                raise ValueError()
            at=frame["at"]
            if type(at) not in (int,float) or not 0<at<10**11:
                raise ValueError()
        except (TypeError,ValueError,KeyError):
            self.failed("无法读取 局域网主机")
            return
        self.server_stale=frame.get("stale") is not False
        self.source_interval=frame["interval"]
        self.received=time.monotonic()-age
        self.cards=metrics
        self.problem=""
        self.pending=False
        self.failures=0
        self.due=time.monotonic()+self.interval
        if at!=self.last:
            self.last=at
            self.sample.emit(metrics)
        self.changed.emit()
