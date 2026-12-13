"""Local-only SSH connection editor. Test a candidate before replacing the saved profile."""
import json
from pathlib import Path
import sys

from PySide6.QtCore import Qt, QProcess, QTimer
from PySide6.QtWidgets import (QCheckBox, QDialog, QFileDialog, QFormLayout, QGroupBox,
    QHBoxLayout, QLabel, QLineEdit, QPushButton, QSpinBox, QVBoxLayout, QWidget)

from ssh_config import ConfigError, read_profile, save_profile, validate

HINTS = {
    "HOST": "请输入主机名或 IP 地址。",
    "PORT": "端口应在 1 到 65535 之间。",
    "USERNAME": "请填写登录用户名。",
    "PASSWORD": "请输入密码或选择本地私钥。",
    "KEY_PATH": "请选择本机上可读的私钥文件。",
    "PIN_FORMAT": "请填写管理员提供的 SHA256 指纹，包含 SHA256: 前缀。",
    "HOST_KEY_CHANGED": "主机指纹不符，已在登录前停止。请向管理员核实。",
    "PRIVATE_KEY": "无法加载私钥，请检查格式和口令。",
    "AUTH_FAILED": "登录失败，请检查用户名和凭据。",
    "TELEMETRY": "请检查目标机的 Python、nvidia-smi 和 GPU 0–3 读取权限。",
    "PYTHON_PATH": "请输入 python3 或目标机 Python 的绝对路径。",
    "LOCAL_PIN_OR_SETUP": "请检查安装依赖和采集脚本的完整性。",
    "DECRYPT": "无法解密旧连接，请用原 Windows 账户打开或重新填写。",
    "SAVE": "测试成功，但保存失败。请检查本机用户目录的写入权限。",
}


def message(code, stage):
    label = {"jump": "跳板机", "target": "目标机", "telemetry": "采集", "local": "本机"}
    default = "连接失败，请核对地址、端口和网络。"
    if stage == "jump_forward":
        default = "请检查跳板机的 TCP 转发权限和目标地址。"
    if stage == "telemetry":
        default = HINTS["TELEMETRY"]
    return label.get(stage.split("_")[0], "连接") + " · " + HINTS.get(code, default)


class Endpoint(QGroupBox):
    def __init__(self, title, previous):
        super().__init__(title)
        self.previous = previous or {}
        form = QFormLayout(self)
        form.setSpacing(10)
        self.fields = {}
        for k, label, hint in [
            ("host", "主机", "域名或 IP 地址"), ("user", "用户名", "SSH 登录名"),
            ("pin", "指纹", "SHA256:…"), ("key", "私钥", "可选，留空使用密码"),
            ("password", "密码", "使用私钥时填写私钥口令")]:
            field = self.fields[k] = QLineEdit()
            field.setMaxLength(2048)
            if k == "password":
                field.setEchoMode(QLineEdit.Password)
                if self.previous.get(k):
                    hint = "连接不变时，留空沿用已保存凭据"
            else:
                field.setText(self.previous.get(k, ""))
                field.setCursorPosition(0)
            field.setPlaceholderText(hint)
            if k == "key":
                choose = QPushButton("选择…")
                choose.setAutoDefault(False)
                choose.clicked.connect(self.browse)
                line = QHBoxLayout()
                line.addWidget(field)
                line.addWidget(choose)
                form.addRow(label, line)
            else:
                form.addRow(label, field)
            if k == "host":
                self.port = QSpinBox()
                self.port.setRange(1, 65535)
                self.port.setValue(self.previous.get("port", 22))
                form.addRow("端口", self.port)

    def browse(self):
        path, _ = QFileDialog.getOpenFileName(self, "选择 SSH 私钥")
        if path:
            self.fields["key"].setText(path)

    def values(self):
        data = {k: v.text().strip() for k, v in self.fields.items() if k != "password"}
        data["port"] = self.port.value()
        same = all(self.previous.get(k) == v for k, v in data.items())
        data["password"] = self.fields["password"].text() or (self.previous.get("password", "") if same else "")
        return data


class ConnectionDialog(QDialog):
    def __init__(self, parent=None, publishing=False):
        super().__init__(parent)
        self.setWindowTitle("Mercury Monitor  ·  SSH 连接")
        self.setMinimumWidth(750)
        self.setStyleSheet("""
            QDialog {background:#111827}
            QWidget {color:#e6edf7; font:13px 'Microsoft YaHei UI'}
            QLabel#note {color:#adc1d9}
            QLabel#title {font-size:19px; font-weight:bold}
            QGroupBox {background:#162032; border:1px solid #33445c; border-radius:8px;
                       margin-top:12px; padding:18px 10px 8px}
            QGroupBox::title {subcontrol-origin:margin; left:12px; color:#86c4ff}
            QLineEdit,QSpinBox,QPushButton {padding:6px; background:#202e44;
                      border:1px solid #394c66; border-radius:5px; selection-background-color:#285db2}
            QLineEdit:focus,QSpinBox:focus,QPushButton:hover {border-color:#86c4ff}
            QPushButton {padding:6px 13px}
            QPushButton#save {background:#2563ce; border-color:#4582ef; color:white}
            QWidget:disabled {color:#8291a7}
        """)
        previous, warning = {}, ""
        try:
            previous = read_profile() or {}
        except ConfigError as exc:
            warning = message(exc.code, exc.stage)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 18, 20, 18)
        layout.setSpacing(12)
        title = QLabel("SSH 连接")
        title.setObjectName("title")
        layout.addWidget(title)
        self.editor = QWidget()
        box = QVBoxLayout(self.editor)
        box.setContentsMargins(0, 0, 0, 0)
        box.setSpacing(12)
        self.use_jump = QCheckBox("通过跳板机连接")
        self.use_jump.setChecked(not previous or bool(previous.get("jump")))
        box.addWidget(self.use_jump)
        hosts = QHBoxLayout()
        hosts.setSpacing(14)
        self.jump = Endpoint("跳板机", previous.get("jump"))
        self.target = Endpoint("目标机 · GPU 0–3", previous.get("target"))
        self.use_jump.toggled.connect(self.jump.setEnabled)
        self.jump.setEnabled(self.use_jump.isChecked())
        hosts.addWidget(self.jump, 1)
        hosts.addWidget(self.target, 1)
        box.addLayout(hosts)
        self.python = QLineEdit(previous.get("python", "python3"))
        form = QFormLayout()
        form.addRow("目标机 Python", self.python)
        box.addLayout(form)
        note = QLabel("请向管理员核对每台主机的 SHA256 指纹。测试通过后，Windows 将为当前用户加密保存连接。")
        note.setObjectName("note")
        box.addWidget(note)
        if publishing:
            box.addWidget(QLabel("本机已启用局域网共享。保存后，新目标机的 GPU 指标、进程和用户名也会共享。"))
        layout.addWidget(self.editor)
        footer = QHBoxLayout()
        self.status = QLabel(warning)
        self.status.setTextFormat(Qt.PlainText)
        self.status.setWordWrap(True)
        footer.addWidget(self.status, 1)
        cancel = QPushButton("取消")
        cancel.clicked.connect(self.reject)
        footer.addWidget(cancel)
        self.test = QPushButton("测试并保存")
        self.test.setObjectName("save")
        self.test.clicked.connect(self.check)
        footer.addWidget(self.test)
        layout.addLayout(footer)
        self.worker = QProcess(self)
        self.worker.started.connect(self.send)
        self.worker.finished.connect(self.finish)
        self.worker.errorOccurred.connect(self.error)
        self.timeout = QTimer(self, singleShot=True, interval=105000)
        self.timeout.timeout.connect(self.expire)
        self.candidate = None

    def check(self):
        if self.candidate or self.worker.state() != QProcess.NotRunning:
            return
        try:
            self.candidate = validate(dict(jump=self.jump.values() if self.use_jump.isChecked() else None,
                                           target=self.target.values(), python=self.python.text().strip()))
        except ConfigError as exc:
            self.status.setText(message(exc.code, exc.stage))
            return
        self.editor.setEnabled(False)
        self.test.setEnabled(False)
        self.status.setText("正在核对主机指纹、登录并试读四张 GPU…")
        self.timeout.start()
        reader = Path(__file__).resolve().with_name("collector.py")
        self.worker.start(sys.executable, ["-I", "-B", str(reader), "--check"])

    def send(self):
        if self.candidate:
            self.worker.write(json.dumps(self.candidate).encode() + b"\n")
            self.worker.closeWriteChannel()

    def reset(self, text):
        self.candidate = None
        self.timeout.stop()
        self.editor.setEnabled(True)
        self.test.setEnabled(True)
        self.status.setText(text)

    def error(self, cause):
        if cause == QProcess.FailedToStart:
            self.reset("测试进程启动失败。请检查本地 Python 安装。")

    def finish(self, code, result):
        raw = bytes(self.worker.readAllStandardOutput())
        self.worker.readAllStandardError()
        if not self.candidate:
            return
        try:
            reply = json.loads(raw)
            if code or result != QProcess.NormalExit or reply != {"ok": True}:
                self.reset(message(reply.get("error"), reply.get("stage", "local")))
                return
            save_profile(self.candidate)
        except ConfigError as exc:
            self.reset(message(exc.code, exc.stage))
        except (ValueError, AttributeError, TypeError):
            self.reset("测试未取得有效回执。请检查安装依赖。")
        else:
            self.reset("")
            self.accept()

    def expire(self):
        self.reset("连接超时，未更改原配置。请检查网络和转发权限。")
        if self.worker.state() != QProcess.NotRunning:
            self.worker.kill()
            self.worker.waitForFinished(1500)

    def reject(self):
        self.expire()
        super().reject()
