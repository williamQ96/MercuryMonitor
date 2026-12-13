"""Read-only Mercury telemetry. Only this fixed program is sent to Mercury."""
import csv
import json
import os
import pwd
import subprocess
import time
from pathlib import Path


def rows(key, fields):
    value = subprocess.check_output(
        ["nvidia-smi", "--query-"+key+"="+fields, "--format=csv,noheader,nounits"],
        timeout=7, text=True, stderr=subprocess.DEVNULL)
    return [list(map(str.strip, r)) for r in csv.reader(value.splitlines()) if r]


def number(s):
    try:
        return int(float(s))
    except ValueError:
        return None


def collect():
    if os.getuid() != os.geteuid():
        raise RuntimeError("wrong host")
    cards = {}
    for row in rows("gpu","index,uuid,name,utilization.gpu,memory.used,memory.total,temperature.gpu,power.draw,power.limit"):
        idx, uuid, name, usage, used, total, temp, watts, limit = row
        if idx not in ("0","1","2","3"):
            continue
        cards[uuid] = dict(index=int(idx), name=name, usage=number(usage), used=number(used),
                           total=number(total), temp=number(temp), watts=number(watts),
                           limit=number(limit), procs=[])
    if sorted(c["index"] for c in cards.values()) != [0,1,2,3]:
        raise RuntimeError("incomplete GPU inventory")
    for uuid, pid, used in rows("compute-apps","gpu_uuid,pid,used_gpu_memory"):
        if uuid not in cards or not pid.isdigit():
            continue
        proc = Path("/proc")/pid
        user, app = "?", "?"
        try:
            uid = proc.stat().st_uid
            try:
                user = pwd.getpwuid(uid).pw_name
            except KeyError:
                user = "uid-"+str(uid)
            app = " ".join((proc/"comm").read_text(errors="replace").split())[:48] or "?"
        except OSError:
            pass
        cards[uuid]["procs"].append(dict(pid=int(pid), user=user, app=app, used=number(used)))
    result = sorted(cards.values(),key=lambda c:c["index"])
    for card in result:
        card["procs"].sort(key=lambda p:-(p["used"] or 0))
    return dict(at=time.time(), cards=result)


if __name__ == "__main__":
    print(json.dumps(collect(),separators=(",",":")))
