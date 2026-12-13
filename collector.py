"""Isolated SSH reader. No interactive shell and no caller-supplied remote commands."""
import contextlib
import hashlib
import json
import logging
from pathlib import Path
import shlex
import socket
import sys

sys.path.append(str(Path(__file__).resolve().parent))
from lan.schema import cards
from ssh_config import ConfigError, read_profile, validate, verify_key

READER_PIN = "cdaf0721d306fa3cc55b8c47026319fdd70fe4dd3ac9f0edb783166fc0719342"


def pinned(path,digest):
    wire=path.read_bytes()
    if path.resolve()!=path or hashlib.sha256(wire).hexdigest()!=digest:
        raise ConfigError("LOCAL_PIN_OR_SETUP")
    return wire


def connect(stack,stream,cfg,stage,report):
    import paramiko
    report["stage"]=stage+"_handshake"
    t=paramiko.Transport(stream)
    stack.callback(t.close)
    t.auth_timeout=20
    t.banner_timeout=15
    t.start_client(timeout=18)
    # Credentials are used only after the expected host key has been checked.
    verify_key(t.get_remote_server_key(),cfg["pin"],stage)
    report["stage"]=stage+"_authentication"
    if cfg.get("key"):
        try:
            key=paramiko.PKey.from_path(cfg["key"],password=(cfg.get("password") or "").encode() or None)
        except Exception as exc:
            raise ConfigError("PRIVATE_KEY",stage) from exc
        t.auth_publickey(cfg["user"],key)
    else:
        t.auth_password(cfg["user"],cfg["password"])
    if not t.is_authenticated():
        raise ConfigError("AUTH_FAILED",stage)
    t.set_keepalive(30)
    return t


@contextlib.contextmanager
def session(profile,report):
    profile=validate(profile)
    with contextlib.ExitStack() as stack:
        jump=profile.get("jump")
        target=profile["target"]
        first=jump or target
        report["stage"]="jump_connect" if jump else "target_connect"
        stream=stack.enter_context(socket.create_connection((first["host"],first["port"]),timeout=12))
        if jump:
            gateway=connect(stack,stream,jump,"jump",report)
            report["stage"]="jump_forward"
            stream=gateway.open_channel("direct-tcpip",(target["host"],target["port"]),("127.0.0.1",0),timeout=15)
            stack.callback(stream.close)
        yield connect(stack,stream,target,"target",report)


def read_frame(transport,cmd):
    with transport.open_session(timeout=10) as ch:
        ch.settimeout(20)
        ch.exec_command(cmd)
        ch.shutdown_write()
        with ch.makefile("rb") as source:
            raw=source.read(262145)
        if len(raw)>262144 or ch.recv_exit_status():
            raise ConfigError("TELEMETRY","telemetry")
        frame=json.loads(raw)
        frame["cards"]=cards(frame["cards"])
        return frame


def main():
    logging.getLogger("paramiko").disabled=True
    logging.getLogger("paramiko.transport").disabled=True
    status={"stage":"local"}
    try:
        args=sys.argv[1:]
        if not sys.flags.isolated or args not in ([],["--once"],["--check"]):
            raise ConfigError("LOCAL_PIN_OR_SETUP")
        reader=pinned(Path(__file__).resolve().with_name("snapshot.py"),READER_PIN)
        checking=args==["--check"]
        cfg=validate(json.loads(sys.stdin.buffer.readline(131072)) if checking else read_profile())
        cmd=shlex.quote(cfg["python"])+" -I -B -c "+shlex.quote(reader.decode())
        with session(cfg,status) as transport:
            status["stage"]="telemetry"
            while True:
                frame=read_frame(transport,cmd)
                print(json.dumps({"ok":True} if checking else frame),flush=True)
                if args or sys.stdin.buffer.readline().strip()!=b"poll":
                    return 0
    except Exception as exc:
        local_error=status["stage"]=="local" or (isinstance(exc,ConfigError) and exc.code=="PRIVATE_KEY")
        stage=status["stage"]
        hold=stage=="local" or stage.endswith("_authentication") or isinstance(exc,ConfigError)
        code="AUTH_FAILED" if stage.endswith("_authentication") else "READ_UNAVAILABLE"
        if stage=="local":code="LOCAL_PIN_OR_SETUP"
        if isinstance(exc,ConfigError):
            stage,code=exc.stage,exc.code
        print(json.dumps(dict(error=code,stage=stage,hold=hold)),flush=True)
        hint="Check SSH settings and the fixed GPU reader."
        if code=="HOST_KEY_CHANGED":
            hint="Verify the server fingerprint with the administrator before retrying."
        elif code in ("AUTH_FAILED","PRIVATE_KEY","PASSWORD"):
            hint="Verify your username, password or local SSH key."
        elif stage=="telemetry":
            hint="Check remote Python, nvidia-smi and access to GPUs 0-3."
        print("Mercury Monitor "+stage+" "+code+". "+hint,file=sys.stderr)
        return 2 if local_error else 3


if __name__=="__main__":
    sys.exit(main())
