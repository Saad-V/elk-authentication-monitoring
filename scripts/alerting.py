"""Manage only the Zetavion rule in the default Kibana space."""
import argparse
from dashboard import api, KQL
from elastic_api import query, index

ID = "d8c72f4a-54a7-455b-b164-502b602b5838"
NAME = "Repeated Failed Login Attempts"
PATH = "alerting/rule/" + ID
TYPE = ".index-threshold"
CONFIG = dict(name=NAME, tags=["zetavion-m5"], actions=[], schedule={"interval":"1m"},
              params=dict(index=[index], timeField="@timestamp", filterKuery=KQL["expression"],
                          aggType="count", groupBy="top", termField="source_ip", termSize=100,
                          thresholdComparator=">=", threshold=[5], timeWindowSize=5, timeWindowUnit="m"))


def rule(setup=False):
    page = api("alerting/rules/_find?per_page=100")
    if page["total"] > len(page["data"]):
        raise RuntimeError("Review additional rule pages before proceeding")
    matches = [r for r in page["data"] if r["id"] == ID or r["name"] == NAME]
    if not matches and setup:
        api(PATH,dict(CONFIG,rule_type_id=TYPE,consumer="stackAlerts",enabled=True))
        return rule()
    if len(matches)!=1 or matches[0]["id"]!=ID:
        raise RuntimeError("Missing rule or name conflict. Check Stack Management > Rules.")
    r = api(PATH)
    if r["rule_type_id"]!=TYPE or "zetavion-m5" not in r["tags"] or r["consumer"]!="stackAlerts":
        raise RuntimeError("Rule identity conflict")
    mismatch = [k for k,v in CONFIG.items() if r.get(k)!=v]
    if mismatch and setup:
        api(PATH,CONFIG,"PUT")
    if not r["enabled"] and setup:
        api(PATH+"/_enable",method="POST")
    if setup:
        return rule()
    if mismatch or not r["enabled"]:
        raise RuntimeError("Check rule settings: "+str(mismatch))
    return r


def history():
    fields = ["instance.id","status","start","end","last_detected","reason"]
    hits = query("/.alerts-stack.alerts-default/_search", {
        "query":{"term":{"kibana.alert.rule.uuid":ID}}, "size":100,
        "sort":[{"kibana.alert.start":"desc"}],
        "_source":["kibana.alert."+f for f in fields]})["hits"]["hits"]
    return [{f:h["_source"].get("kibana.alert."+f) for f in fields} for h in hits]


if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("action", choices=["setup","status","history"])
    r=rule((cmd:=parser.parse_args().action)=="setup")
    print(NAME,ID,"enabled",r["enabled"],r["params"],r["schedule"])
    print(r["execution_status"],r.get("last_run"))
    if cmd=="history":
        for item in history():
            print(item)
