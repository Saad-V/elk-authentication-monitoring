"""Run the actual filter with stdin/stdout only inside the running container."""
import json
import subprocess
from generate_logs import DEFAULT

pipeline = (DEFAULT.parents[1] / "logstash/pipeline/logstash.conf").read_text()
config = "input { stdin { codec => json } }\nfilter {" + pipeline.split("filter {", 1)[1].split("output {", 1)[0]
config += 'output { stdout { codec => json_lines } }'
base = json.loads(DEFAULT.open().readline())
cases = [
    ({}, "successful_login"), ({"status": "failure"}, "failed_login"),
    ({"status": None}, "unclassified"), ({"action": "logout"}, "unclassified"),
    ({"status": "unknown"}, "unclassified"), ({"action": None}, "unclassified"),
    ({"status": ["success"]}, "unclassified"), ({"username": ""}, "unclassified"),
    ({"source_ip": "invalid"}, "unclassified"), ({"timestamp": "bad"}, "unclassified"),
    ({"auth_result": ["failed_login"]}, "successful_login")
]
lines = []
for i, (patch, _) in enumerate(cases):
    row = dict(base, event_id=str(i)) | patch
    lines.append(json.dumps({k: v for k, v in row.items() if v is not None}))
run = subprocess.run(["docker", "compose", "exec", "-T", "-e", "LS_JAVA_OPTS=-Xms128m -Xmx256m",
                      "logstash", "bin/logstash", "--path.data", "/tmp/m3fixtures", "--log.level", "error",
                      "--api.http.host", "127.0.0.1", "--api.http.port", "9699", "-w", "1", "-e", config], input="\n".join(lines)+"\n", text=True,
                     stdout=subprocess.PIPE, check=True, timeout=180)
events = [json.loads(s) for s in run.stdout.splitlines() if s.startswith("{")]
if len(events) != len(cases):
    raise SystemExit(f"Unexpected output count: {len(events)}")
for event in events:
    key = int(event["event_id"])
    if event.get("auth_result") != cases[key][1] or "_rubyexception" in event.get("tags", []):
        raise SystemExit(f"Failed case {key}: {event}")
print(len(events), "isolated filter cases passed")
