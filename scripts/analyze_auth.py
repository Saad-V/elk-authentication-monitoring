"""Run the Dev Tools requests and compare UTC buckets with sliding windows."""
import json
from collections import Counter, defaultdict, deque
from datetime import datetime, timezone
from elastic_api import root, index, query

requests = (root / "queries/authentication-analysis.http").read_text().strip().split("\n\n")
for block in requests:
    title, path, body = block.split("\n", 2)
    print(title)
    response = query(path.removeprefix("GET " + index + "/"), json.loads(body), "GET")
    if response.get("timed_out") or response["_shards"]["failed"]:
        raise SystemExit("Incomplete response")
    if "count" in response:
        print(response["count"])
        if title.startswith("# 2.") and response["count"] != 1500:
            raise SystemExit("Wait for the complete M3 sample before analysis")
    elif "aggregations" not in response:
        for hit in response["hits"]["hits"]:
            d = hit["_source"]
            print(d["@timestamp"], hit["_id"], d["username"], d["source_ip"], d["reason"])
    else:
        name, agg = next(iter(response["aggregations"].items()))
        buckets = agg["buckets"]
        if name == "spikes":
            excluded = {b["key"] for b in buckets}
        if name == "timeline":
            print(len(buckets), "buckets", sum(b["doc_count"] for b in buckets), "failures")
            background = [b["doc_count"] for b in buckets if b["doc_count"] < 20]
            print("Background counts -> buckets", sorted(Counter(background).items()),
                  "mean", sum(background)/len(background))
        elif name == "ips":
            counts = [(t["doc_count"], b["key"], t["key_as_string"])
                      for b in buckets for t in b["times"]["buckets"]]
            print("Fixed maximum", max(counts), "at least five", sum(n>=5 for n,_,_ in counts))
        else:
            for b in buckets:
                print(b.get("key_as_string", b["key"]), b["doc_count"])

# Each rolling window ends on a failure and excludes its left boundary.
hits = query("_search", {"size": 10000, "query": {"term": {"auth_result": "failed_login"}},
                         "_source": ["source_ip", "@timestamp"], "sort": [{"@timestamp":"asc"}]})["hits"]
if len(hits["hits"]) != hits["total"]["value"]:
    raise SystemExit("Incomplete sliding window input")
windows = defaultdict(deque)
background_windows = defaultdict(deque)
background_peak = 0
peaks = {}
for hit in hits["hits"]:
    ip = hit["_source"]["source_ip"]
    t = hit["sort"][0]
    if t // 300000 * 300000 not in excluded:
        quiet = background_windows[ip]
        while quiet and quiet[0] <= t - 300000:
            quiet.popleft()
        quiet.append(t)
        background_peak = max(background_peak, len(quiet))
    window = windows[ip]
    while window and window[0] <= t - 300000:
        window.popleft()
    window.append(t)
    peaks[ip] = max(peaks.get(ip, (0, 0)), (len(window), t))
n, t, ip = max((n,t,ip) for ip,(n,t) in peaks.items())
print("Sliding maximum", n, ip, datetime.fromtimestamp(t/1000, timezone.utc))
print("Sliding peak -> number of IPs", sorted(Counter(n for n,t in peaks.values()).items()))


print("Background sliding maximum per IP", background_peak)
