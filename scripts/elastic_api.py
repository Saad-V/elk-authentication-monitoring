import base64
import json
import ssl
from urllib.request import Request, urlopen
from generate_logs import DEFAULT

root = DEFAULT.parents[1]
context = ssl.create_default_context(cafile=str(root / "ca.crt"))
env = dict(line.split("=", 1) for line in (root / ".env").read_text().splitlines() if "=" in line)
auth = base64.b64encode(("elastic:" + env["ELASTIC_PASSWORD"]).encode()).decode()
index = "zetavion-auth-logs"


def query(path, body=None, method=None):
    target = path if path.startswith("/") else f"/{index}/{path}"
    req = Request(f"https://127.0.0.1:9200{target}", method=method,
                  data=json.dumps(body).encode() if body else None,
                  headers={"Authorization": "Basic " + auth, "Content-Type": "application/json"})
    with urlopen(req, context=context, timeout=30) as response:
        return json.load(response)
