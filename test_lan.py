import json
import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace

from network import Publisher,endpoint
from lan.schema import cards,status


class LanTests(unittest.TestCase):
    def test_private_clients_only(self):
        self.assertTrue(endpoint("192.168.1.20").endswith("/monitor/status.json"))
        for host in ("0.0.0.0","8.8.8.8","example.com","192.168.1.2/path","127.0.0.1"):
            with self.assertRaises(ValueError):
                endpoint(host)

    def test_stale_and_allowlist(self):
        raw=[dict(index=i,name="GPU",used=1,total=2,temp=None,watts=None,limit=None,
                  usage=50,internal="test",procs=[dict(pid=1,user="u",app="py",used=1,argv="hidden")])
             for i in range(4)]
        data=dict(cards=raw,interval=15,at=time.time()-80,stale=False)
        result=status(data)
        self.assertTrue(result["stale"])
        self.assertNotIn("internal",result["cards"][0])
        self.assertNotIn("argv",result["cards"][0]["procs"][0])
        with self.assertRaises(ValueError):cards(raw[:3])
        signal=SimpleNamespace(connect=lambda f:None)
        feed=SimpleNamespace(interval=15,cards=raw,stale=lambda:False,changed=signal,sample=signal)
        with tempfile.TemporaryDirectory() as tmp:
            publisher=Publisher(feed,tmp)
            publisher.received(raw)
            self.assertFalse(status(json.loads(publisher.path.read_bytes()))["stale"])
            publisher.flush(True)
            self.assertTrue(status(json.loads(publisher.path.read_bytes()))["stale"])
