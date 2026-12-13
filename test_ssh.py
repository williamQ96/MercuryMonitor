"""Loopback-only SSH integration tests. The fixtures never run a shell or access a GPU."""
import json
from pathlib import Path
import secrets
import socket
import subprocess
import sys
from tempfile import TemporaryDirectory
import threading
import unittest
from unittest.mock import patch

import paramiko
from PySide6.QtWidgets import QApplication

from ssh_config import fingerprint, read_profile, save_profile
from ssh_dialog import ConnectionDialog

ROOT = Path(__file__).resolve().parent


class ForwardedStream:
    """The outer transport may have already received EOF on client disconnect."""
    def __init__(self, channel):
        self.channel = channel

    def __getattr__(self, name):
        return getattr(self.channel, name)

    def close(self):
        try:
            self.channel.close()
        except (OSError, EOFError):
            pass


class Server(paramiko.ServerInterface):
    def __init__(self, expected):
        self.expected = expected
        self.attempts = 0
        self.command = threading.Event()
        self.destination = None

    def check_auth_password(self, username, password):
        self.attempts += 1
        return paramiko.AUTH_SUCCESSFUL if (username, password) == self.expected else paramiko.AUTH_FAILED

    def check_auth_publickey(self, username, key):
        return self.check_auth_password(username, key)

    def check_channel_direct_tcpip_request(self, chanid, origin, destination):
        self.destination = destination
        return paramiko.OPEN_SUCCEEDED

    def check_channel_request(self, kind, chanid):
        return paramiko.OPEN_SUCCEEDED if kind == "session" else paramiko.OPEN_FAILED_ADMINISTRATIVELY_PROHIBITED

    def check_channel_exec_request(self, channel, command):
        if b"nvidia-smi" not in command:
            return False
        self.command.set()
        return True


class SSHTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.keys = [paramiko.ECDSAKey.generate() for _ in range(2)]
        self.servers = []
        self.cfg = {"python": "python3"}
        for i, stage in enumerate(("jump", "target")):
            password = secrets.token_hex(12)
            self.cfg[stage] = dict(host="127.0.0.1" if not i else "compute.invalid", port=22,
                user=stage, password=password, key="", pin=fingerprint(self.keys[i]))
            self.servers.append(Server((stage, password)))

    def serve(self, listener, direct):
        with listener, listener.accept()[0] as sock:
            stream = sock
            transports = []
            try:
                for i in ([1] if direct else [0, 1]):
                    t = paramiko.Transport(stream if stream is sock else ForwardedStream(stream))
                    transports.append(t)
                    t.add_server_key(self.keys[i])
                    t.start_server(server=self.servers[i])
                    stream = t.accept(timeout=8)
                    if stream is None:
                        return
                if self.servers[1].command.wait(5):
                    frame = {"cards": [dict(index=i, name="GPU", usage=1, used=0, total=1,
                        temp=None, watts=None, limit=None, procs=[]) for i in range(4)]}
                    stream.sendall(json.dumps(frame).encode())
                    stream.send_exit_status(0)
                    stream.shutdown_write()
                    transports[-1].join(3)
            except (EOFError, OSError, paramiko.SSHException):
                pass
            finally:
                for t in reversed(transports):
                    t.close()

    def listen(self):
        listener = socket.socket()
        listener.bind(("127.0.0.1", 0))
        listener.listen(1)
        listener.settimeout(12)
        first = self.cfg["jump"] or self.cfg["target"]
        first.update(host="127.0.0.1", port=listener.getsockname()[1])
        thread = threading.Thread(target=self.serve, args=(listener, not self.cfg["jump"]), daemon=True)
        thread.start()
        self.addCleanup(thread.join, 2)

    def run_check(self):
        result = subprocess.run([sys.executable, "-I", "-B", str(ROOT/"collector.py"), "--check"],
            input=json.dumps(self.cfg), text=True, capture_output=True, timeout=20)
        for key in ("jump", "target"):
            if self.cfg[key]:
                self.assertNotIn(self.cfg[key]["password"], result.stdout + result.stderr)
        return result.returncode, json.loads(result.stdout), result.stderr

    def test_two_hops(self):
        self.listen()
        self.assertEqual(self.run_check(), (0, {"ok": True}, ""))
        self.assertEqual(self.servers[0].destination, ("compute.invalid", 22))
        self.assertEqual([s.attempts for s in self.servers], [1, 1])

    def test_wrong_target_pin_no_credentials_sent(self):
        self.listen()
        self.cfg["target"]["pin"] = self.cfg["jump"]["pin"]
        code, reply, err = self.run_check()
        self.assertEqual(code, 3)
        self.assertEqual(reply, dict(stage="target", error="HOST_KEY_CHANGED", hold=True))
        self.assertIn("target HOST_KEY_CHANGED", err)
        self.assertEqual([s.attempts for s in self.servers], [1, 0])

    def test_auth_failure_holds(self):
        self.listen()
        self.cfg["jump"]["password"] = secrets.token_hex(10)
        code, reply, err = self.run_check()
        self.assertEqual(code, 3)
        self.assertEqual(reply, dict(stage="jump_authentication", error="AUTH_FAILED", hold=True))
        self.assertIn("jump_authentication AUTH_FAILED", err)
        self.assertEqual([s.attempts for s in self.servers], [1, 0])

    def test_direct_encrypted_private_key(self):
        self.cfg["jump"] = None
        self.listen()
        with TemporaryDirectory() as tmp:
            key = paramiko.RSAKey.generate(2048)
            file = Path(tmp)/"test.key"
            key.write_private_key_file(str(file), password=self.cfg["target"]["password"])
            self.servers[1].expected = ("target", key)
            self.cfg["target"]["key"] = str(file)
            self.assertEqual(self.run_check(), (0, {"ok": True}, ""))

    def test_invalid_pin(self):
        self.cfg["jump"]["pin"] = ""
        code, reply, err = self.run_check()
        self.assertEqual(code, 2)
        self.assertEqual(reply, dict(stage="jump", error="PIN_FORMAT", hold=True))
        self.assertIn("jump PIN_FORMAT", err)

    def test_gui_never_reuses_password_for_changed_host(self):
        with patch("ssh_dialog.read_profile", return_value=self.cfg):
            dialog = ConnectionDialog()
        self.assertFalse(dialog.jump.fields["password"].text())
        self.assertEqual(dialog.jump.values(), self.cfg["jump"])
        dialog.jump.fields["host"].setText("changed.invalid")
        self.assertFalse(dialog.jump.values()["password"])
        dialog.check()
        self.assertIsNone(dialog.candidate)
        dialog.reject()

    @unittest.skipUnless(sys.platform == "win32", "Requires Windows DPAPI")
    def test_dpapi_and_dialog(self):
        self.listen()
        with TemporaryDirectory() as tmp:
            file = Path(tmp)/"profile.dpapi"
            with patch("ssh_dialog.read_profile", return_value=None), \
                 patch("ssh_dialog.save_profile", side_effect=lambda cfg: save_profile(cfg, file)):
                dialog = ConnectionDialog()
                for name in ("jump", "target"):
                    host = getattr(dialog, name)
                    host.port.setValue(self.cfg[name]["port"])
                    for k, field in host.fields.items():
                        field.setText(self.cfg[name][k])
                dialog.check()
                self.assertTrue(dialog.worker.waitForFinished(20000))
                self.assertTrue(dialog.result(), dialog.status.text())
            self.assertEqual(read_profile(file), self.cfg)
            self.assertNotIn(self.cfg["target"]["password"].encode(), file.read_bytes())
