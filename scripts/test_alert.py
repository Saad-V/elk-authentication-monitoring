"""Exercise one scheduled index threshold rule with isolated, temporary documents."""
import json
import subprocess
import time
import uuid
from datetime import datetime, timezone, timedelta
from elastic_api import root, query
from alerting import rule, history

A, B = "192.0.2.241", "198.51.100.242"
STATE = root / "data/m5-run.json"
SERVICE = "zetavion-m5-test"
CASES = [(A,"failure")]*4 + [(A,"success"),(B,"failure"),(A,"failure")]


def now():
    return datetime.now(timezone.utc)


def record(run, i):
    ip, status = CASES[i]
    return dict(event_id=f"m5-{run}-{i}", username="fixture-user", service=SERVICE,
                source_ip=ip, action="login", status=status,
                reason="authenticated" if status=="success" else "invalid_password")


def send(run, positions):
    pipeline = (root/"logstash/pipeline/logstash.conf").read_text()
    config = 'input { stdin { codec => json { ecs_compatibility => "disabled" } } }\nfilter {' + pipeline.split("filter {",1)[1]
    stamp = now().isoformat(timespec="milliseconds").replace("+00:00","Z")
    rows = [dict(record(run,i),timestamp=stamp) for i in positions]
    print("Submitting", stamp, [r["event_id"] for r in rows], flush=True)
    subprocess.run(["docker","compose","exec","-T","-e","LS_JAVA_OPTS=-Xms128m -Xmx256m",
                    "logstash","bin/logstash","--path.data","/tmp/m5fixtures","--log.level","error",
                    "--api.http.host","127.0.0.1","--api.http.port","9698","-w","1","-e",config],
                   cwd=root,input="".join(json.dumps(r)+"\n" for r in rows),text=True,check=True,timeout=160)
    for _ in range(30):
        hits=query("_search",{"query":{"ids":{"values":[r["event_id"] for r in rows]}}})["hits"]["hits"]
        if len(hits)==len(rows):
            for h in hits:
                r=next(r for r in rows if r["event_id"]==h["_id"])
                d=h["_source"]
                expected="failed_login" if r["status"]=="failure" else "successful_login"
                if not r.items()<=d.items() or d["auth_result"]!=expected or d["@timestamp"]!=stamp:
                    raise RuntimeError(d["event_id"])
            print("Verified",len(rows),"classified records",now(),flush=True)
            return datetime.fromisoformat(stamp)
        time.sleep(1)
    raise RuntimeError("Check Logstash ingestion")


def start():
    rule()
    if query("_count",{"query":{"terms":{"source_ip":[A,B]}}})["count"]:
        raise RuntimeError("Test addresses already in use")
    run=uuid.uuid4().hex
    STATE.parent.mkdir(exist_ok=True)
    with STATE.open("x") as f:
        f.write(run)
    return run


def evaluate(after, expected):
    for _ in range(40):
        r=rule()
        execution=r["execution_status"]
        when=datetime.fromisoformat(execution["last_execution_date"])
        if when>after and execution["status"] in ("ok","active") and r["last_run"]["outcome"]=="succeeded":
            print(execution,r["last_run"]["alerts_count"],flush=True)
            break
        time.sleep(5)
    else:
        raise TimeoutError("No completed evaluation")
    items=history()
    print(items[:3],flush=True)
    active=[h for h in items if h["status"]=="active"]
    if any(h["instance.id"]==B for h in active) or any(h["instance.id"]==A for h in active)!=expected:
        raise RuntimeError("Unexpected test IP state")
    return items


def counts():
    values=[]
    for ip in [A,B]:
        conditions=[{"term":{"source_ip":ip}},{"term":{"auth_result":"failed_login"}},
                    {"range":{"@timestamp":{"gte":"now-5m","lte":"now"}}}]
        values.append(query("_count",{"query":{"bool":{"filter":conditions}}})["count"])
        print(ip,values[-1],flush=True)
    return values


def cleanup():
    if not STATE.exists():
        print("No local test run to clean.")
        return
    run=uuid.UUID(hex=STATE.read_text()).hex
    ids=[record(run,i)["event_id"] for i in range(len(CASES))]
    docs=query("_mget",{"ids":ids})["docs"]
    for i,doc in enumerate(docs):
        if doc["found"] and not record(run,i).items()<=doc["_source"].items():
            raise RuntimeError("Unexpected content. Refusing cleanup.")
    for doc in docs:
        if doc["found"]:
            path=f"_doc/{doc['_id']}?if_seq_no={doc['_seq_no']}&if_primary_term={doc['_primary_term']}&refresh=wait_for"
            print(query(path,method="DELETE")["result"],doc["_id"])
    if query("_count",{"query":{"ids":{"values":ids}}})["count"]:
        raise RuntimeError("Cleanup incomplete")
    STATE.unlink()


def lifecycle():
    run=start()
    first=send(run,range(6))
    if counts()!=[4,1]:
        raise RuntimeError("Expected separate counts of four and one")
    evaluate(now(),False)
    send(run,[6])
    if counts()!=[5,1]:
        raise RuntimeError("Expected separate counts of five and one")
    alerts=evaluate(now(),True)
    active=next(h for h in alerts if h["instance.id"]==A and h["status"]=="active")
    print("Waiting for natural expiration",flush=True)
    time.sleep(max(0,(first+timedelta(minutes=5)-now()).total_seconds()))
    items=evaluate(now(),False)
    if not any(h["instance.id"]==A and h["start"]==active["start"] and h["end"]
               and h["status"]=="recovered" for h in items):
        raise RuntimeError("Recovery not confirmed")
    print("Recovery confirmed. Run cleanup after inspecting the test.")


if __name__=="__main__":
    import argparse
    parser=argparse.ArgumentParser()
    parser.add_argument("command",choices=["run","counts","cleanup"])
    {"run":lifecycle,"counts":counts,"cleanup":cleanup}[parser.parse_args().command]()
