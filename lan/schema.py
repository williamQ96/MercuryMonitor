"""Small, explicit public data contract shared by host, gateway and viewer."""
import math
import time


def number(value,limit=10**9,optional=True):
    if value is None and optional:
        return None
    if type(value) is not int or not 0 <= value <= limit:
        raise ValueError("invalid GPU metric")
    return value


def text(value):
    if not isinstance(value,str) or len(value)>100 or not value.isprintable():
        raise ValueError("invalid display name")
    return value


def cards(raw):
    if not isinstance(raw,list) or len(raw)!=4:
        raise ValueError("four cards required")
    clean=[]
    for idx,g in enumerate(raw):
        if number(g["index"],3,False)!=idx or not isinstance(g["procs"],list) or len(g["procs"])>512:
            raise ValueError("invalid GPU inventory")
        card=dict(index=idx,name=text(g["name"]),usage=number(g["usage"],100),
                  **{k:number(g[k]) for k in ("used","total","temp","watts","limit")})
        card["procs"]=[dict(pid=number(p["pid"],2**32,False),app=text(p["app"]),
                            user=text(p["user"]),used=number(p["used"])) for p in g["procs"]]
        clean.append(card)
    return clean


def status(data):
    at=data["at"]
    interval=data["interval"]
    if type(at) not in (int,float) or not math.isfinite(at) or at<=0 or at>time.time()+5:
        raise ValueError("invalid sample time")
    if type(interval) is not int or interval not in (5,15,30,60,120):
        raise ValueError("invalid interval")
    age=max(0,int(time.time()-at))
    return dict(at=at,age=age,interval=interval,cards=cards(data["cards"]),
                stale=data.get("stale") is not False or age>max(35,interval*2+5))
