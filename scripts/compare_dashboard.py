"""Compare Kibana panel boundaries with the sample index (UTC)."""
import sys
from elastic_api import query


def compare(start, end):
    interval = {"range": {"@timestamp": {"gte": start, "lte": end}}}
    result = query("_search", {
        "size": 0, "query": {"bool": {"filter": [interval, {"term": {"auth_result": "failed_login"}}]}},
        "aggs": {"top": {"terms": {"field":"source_ip", "size":10}},
                 **{n: {"date_histogram": {"field":"@timestamp", "fixed_interval":n,
                                           "min_doc_count":0, "time_zone":"UTC"}} for n in ("5m","15m")}}
    })
    print(start, end, "failures", result["hits"]["total"]["value"])
    aggs = result["aggregations"]
    print([(b["key"],b["doc_count"]) for b in aggs["top"]["buckets"]])
    for n in ("15m","5m"):
        buckets = aggs[n]["buckets"]
        print(n, "total",sum(b["doc_count"] for b in buckets), "busy buckets",
              [(b["key_as_string"], b["doc_count"]) for b in buckets if b["doc_count"]>=20])


if __name__ == "__main__":
    compare(*(sys.argv[1:] or ["now-24h","now"]))
