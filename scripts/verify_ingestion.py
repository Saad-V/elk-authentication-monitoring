"""Check the complete default dataset using the local Elasticsearch API."""
import argparse
import json
from collections import Counter
from datetime import datetime
from generate_logs import DEFAULT, summary
from elastic_api import root, query, index


def check(condition, message):
    if not condition:
        raise SystemExit(message)


rows = [json.loads(line) for line in DEFAULT.read_text(encoding="utf-8").splitlines()]
stats = summary(rows)
print("File:", stats)
check([stats[k] for k in ("total", "success", "failure", "users", "ips")] ==
      [10000, 8500, 1500, 25, 50], "Unexpected file statistics")
check(len({row["event_id"] for row in rows}) == len(rows), "Duplicate ID")
check(rows == sorted(rows, key=lambda r: r["timestamp"]), "Out of order")
schema = json.loads((root / "logstash/config/index.json").read_text())
mapping = query("_mapping")[index]["mappings"]
settings = query("_settings")[index]["settings"]["index"]
for key, value in schema["settings"].items():
    check(settings[key] == str(value), key)
for field, spec in schema["mappings"]["properties"].items():
    check(mapping["properties"][field]["type"] == spec["type"], field)
print("Mappings and shard settings OK")
parser = argparse.ArgumentParser()
parser.add_argument("--sample-only", action="store_true", help="Verify sample IDs during M5 testing")
selection = {"prefix": {"event_id": "sample-"}} if parser.parse_args().sample_only else {"match_all": {}}
count = query("_count", {"query": selection})["count"]
print("Index count:", count)
check(count == len(rows), "Wait for ingestion or check for stale documents")
bad = query("_count", {"query": {"terms": {"tags": ["_dateparsefailure", "_jsonparsefailure"]}}})
check(bad["count"] == 0, "Parse failures")
check(query("/_cluster/health/" + index)["status"] == "green", "Project health")
expected = {("login", "failure"): "failed_login", ("login", "success"): "successful_login"}
docs = []
versions = Counter()
page = {"query": selection, "size": 1000, "version": True, "sort": [{"event_id": "asc"}]}
while len(docs) < count:
    result = query("_search", page)
    hits = result["hits"]["hits"]
    check(hits and not result["timed_out"] and not result["_shards"]["failed"], "Incomplete search")
    for hit in hits:
        doc = hit["_source"]
        row = rows[len(docs)]
        check(hit["_id"] == row["event_id"] and row.items() <= doc.items(), row["event_id"])
        check(datetime.fromisoformat(doc["@timestamp"]) == datetime.fromisoformat(row["timestamp"]),
              "Incorrect event time")
        result = doc.get("auth_result")
        check(isinstance(result, str) and result == expected.get((row["action"], row["status"]), "unclassified"),
              f"Incorrect classification for {row['event_id']}")
        versions[hit["_version"]] += 1
        docs.append(doc)
    page["search_after"] = hits[-1]["sort"]
print("Index:", summary(docs))
print("All fields, IDs and timestamps match. Versions:", dict(versions))

counts = Counter(d["auth_result"] for d in docs)
check(counts == {"failed_login": 1500, "successful_login": 8500}, "Classification totals")
print("Project green. Outcomes:", dict(counts), "unclassified:", counts["unclassified"])
