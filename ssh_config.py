"""Per-user SSH configuration. Saved profiles are encrypted by Windows DPAPI."""
import base64
import hashlib
import hmac
import json
import os
from pathlib import Path
import re
import tempfile

APP = Path.home()/"AppData/Local/MercuryMonitor"
PROFILE = APP/"connection.dpapi"


class ConfigError(ValueError):
    def __init__(self, code, stage="local"):
        super().__init__(code)
        self.code, self.stage = code, stage


def validate(profile):
    python = profile.get("python") if isinstance(profile,dict) else None
    if not isinstance(python,str) or not re.fullmatch(r"(?:/(?:[\w.+-]+/)*)?python(?:3(?:\.\d+)?)?",python):
        raise ConfigError("PYTHON_PATH")
    for stage in ("jump","target"):
        cfg=profile.get(stage)
        if stage=="jump" and cfg is None:
            continue
        if not isinstance(cfg,dict) or not isinstance(cfg.get("host"),str) or not re.fullmatch(r"[a-zA-Z0-9_:.%-]{1,253}",cfg.get("host","")):
            raise ConfigError("HOST",stage)
        if type(cfg.get("port")) is not int or not 1<=cfg["port"]<=65535:
            raise ConfigError("PORT",stage)
        if not isinstance(cfg.get("user"),str) or not cfg.get("user") or any(c.isspace() for c in cfg["user"]):
            raise ConfigError("USERNAME",stage)
        if not isinstance(cfg.get("pin"),str) or not re.fullmatch(r"SHA256:[A-Za-z0-9+/]{43}",cfg.get("pin","")):
            raise ConfigError("PIN_FORMAT",stage)
        if not isinstance(cfg.get("password",""),str):
            raise ConfigError("PASSWORD",stage)
        if not isinstance(cfg.get("key",""),str):
            raise ConfigError("KEY_PATH",stage)
        if cfg.get("key"):
            if cfg["key"].startswith(("\\\\","//")) or not Path(cfg["key"]).is_absolute() or not Path(cfg["key"]).is_file():
                raise ConfigError("KEY_PATH",stage)
        elif not cfg.get("password"):
            raise ConfigError("PASSWORD",stage)
    return profile


def read_profile(path=PROFILE):
    if not path.exists():
        return None
    try:
        import win32crypt
        raw=win32crypt.CryptUnprotectData(path.read_bytes(),None,None,None,1)[1]
        return json.loads(raw)
    except Exception as exc:
        raise ConfigError("DECRYPT") from exc


def save_profile(profile,path=PROFILE):
    validate(profile)
    try:
        import win32crypt
        encrypted=win32crypt.CryptProtectData(json.dumps(profile).encode(),"Mercury Monitor",None,None,None,1)
        path.parent.mkdir(parents=True,exist_ok=True)
        with tempfile.NamedTemporaryFile(dir=path.parent,delete=False,suffix=".dpapi") as out:
            tmp=Path(out.name)
            out.write(encrypted)
            out.flush()
            os.fsync(out.fileno())
        try:
            if read_profile(tmp)!=profile:
                raise ConfigError("DECRYPT")
            os.replace(tmp,path)
        finally:
            tmp.unlink(missing_ok=True)
    except Exception as exc:
        raise ConfigError("SAVE") from exc


def fingerprint(key):
    digest=hashlib.sha256(key.asbytes()).digest()
    return "SHA256:"+base64.b64encode(digest).decode().rstrip("=")


def verify_key(key,expected,stage):
    if not hmac.compare_digest(fingerprint(key),expected):
        raise ConfigError("HOST_KEY_CHANGED",stage)


def launcher():
    """An optional local adapter keeps existing installations usable during migration."""
    import sys
    if PROFILE.exists():
        return sys.executable,Path(__file__).resolve().with_name("collector.py")
    file=APP/"host.json"
    if file.is_file():
        cfg=json.loads(file.read_bytes())
        reader=APP/"local-reader/collector.py"
        if cfg.get("reader_python") and reader.is_file() and reader.resolve()==reader:
            if not hmac.compare_digest(hashlib.sha256(reader.read_bytes()).hexdigest(),cfg["reader_sha256"]):
                raise ConfigError("ADAPTER_CHANGED")
            return cfg["reader_python"],reader
    return None
