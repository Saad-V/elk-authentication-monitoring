import json
from urllib.request import Request, urlopen
from urllib.error import HTTPError
from elastic_api import auth, root, query, index

def api(path, body=None, method=None):
    req = Request("http://127.0.0.1:5601/api/"+path, method=method,
                  data=json.dumps(body).encode() if body is not None else None,
                  headers={"Authorization":"Basic "+auth,"kbn-xsrf":"m4","Content-Type":"application/json"})
    try:
        with urlopen(req, timeout=60) as response:
            return response.read() if "ndjson" in response.headers.get_content_type() else json.load(response)
    except HTTPError as e:
        print(e.code, e.reason)
        raise

TITLE = "Authentication Security Monitoring"
VIEW = "Zetavion Authentication Logs"
ROLLING = {"from":"now-24h","to":"now"}
HISTORY = {"from":"2026-12-29T06:26:37.010Z","to":"2026-12-30T06:26:37.010Z"}
KQL = dict(language="kql", expression='auth_result: "failed_login"')
EXPORT = root / "kibana/exports/authentication-security-monitoring.ndjson"


def color(hexcode):
    return dict(type="static", color=hexcode)


def build(view, period):
    source = dict(type="data_view_reference", ref_id=view)
    def panel(title, x, y, w, h, **config):
        return dict(type="vis", grid=dict(x=x,y=y,w=w,h=h),
                    config=dict(title=title, query=KQL, **config))

    def series(kind, dimension, hue):
        return dict(type=kind, data_source=source, x=dimension,
                    y=[dict(operation="count", label="Failed logins", color=color(hue))])

    def time_axis(interval):
        return dict(operation="date_histogram", field="@timestamp", suggested_interval=interval,
                    include_empty_rows=True, label="Time")

    metric = dict(type="primary", operation="count", label="Failed logins",
                  apply_color_to="value", color=color("#D36086"))
    ips = dict(operation="terms", fields=["source_ip"], limit=10, label="Source IP",
               rank_by=dict(type="metric", direction="desc", metric_index=0))
    threshold = dict(operation="static_value", value=20, label="20", text=dict(visible=True),
                     position="right", stroke_width=2, stroke_dash="dashed", color=color("#E7664C"))
    reference = dict(type="reference_lines", data_source=source, thresholds=[threshold])
    panels = [
        panel("Failed Logins | Last 24 Hours",0,0,15,10,type="metric",data_source=source,
              metrics=[metric],time_range=ROLLING),
        panel("Failed Authentication Activity Over Time",15,0,33,10,type="xy",
              layers=[series("area", time_axis("15m"), "#6092C0")]),
        panel("Top 10 Source IP Addresses",0,10,24,13,type="xy",
              layers=[series("bar_horizontal",ips,"#209D94")],
              styling=dict(bars=dict(data_labels=dict(visible=True)))),
        panel("Authentication Failure Spikes",24,10,24,13,type="xy",
              axis={"y":{"title":{"text":"Failed logins (threshold 20)","visible":True}}}, layers=[series("bar", time_axis("5m"), "#D6A137"),reference])
    ]
    return dict(title=TITLE,description="Failed authentication activity, source attribution and abnormal login patterns.",
                time_range=period,panels=panels)


def setup(period):
    views = [v for v in api("data_views")["data_view"] if v["title"] == index]
    if not views:
        views = [api("data_views/data_view",dict(data_view=dict(name=VIEW,title=index,timeFieldName="@timestamp")))["data_view"]]
    if len(views)!=1 or views[0]["name"]!=VIEW:
        raise SystemExit("Check conflicting data views")
    view = views[0]["id"]
    if api("data_views/data_view/"+view)["data_view"]["timeFieldName"]!="@timestamp":
        raise SystemExit("Unexpected time field")
    body = build(view,period)
    listing = api("dashboards")
    if listing["meta"]["total"]>len(listing["data"]):
        raise SystemExit("Check additional dashboard pages before creating")
    matches = [x for x in listing["data"] if x["data"]["title"]==TITLE]
    if matches:
        if len(matches)!=1 or matches[0]["data"].get("description")!=body["description"]:
            raise SystemExit("Conflicting dashboard title")
        result = api("dashboards/"+matches[0]["id"],body,"PUT")
    else:
        result = api("dashboards",body)
    return result["id"]


def verify(export=False):
    from elastic_api import env
    views = [v for v in api("data_views")["data_view"] if v["title"]==index]
    assert len(views)==1
    view = api("data_views/data_view/"+views[0]["id"])["data_view"]
    assert view["name"]==VIEW and view["timeFieldName"]=="@timestamp"
    fields = "@timestamp,auth_result,source_ip,username,reason,service"
    caps = query("_field_caps?fields="+fields)["fields"]
    for field in fields.split(","):
        assert all(t["aggregatable"] for t in caps[field].values()), field
    matches = [d for d in api("dashboards")["data"] if d["data"]["title"]==TITLE]
    assert len(matches)==1
    uid = matches[0]["id"]
    dashboard = api("dashboards/"+uid)["data"]
    assert dashboard["time_range"]==ROLLING
    panels = dashboard["panels"]
    assert len(panels)==4
    for panel in panels:
        config = panel["config"]
        assert config["query"]==KQL
        for layer in config.get("layers",[config]):
            assert layer["data_source"]["ref_id"]==view["id"]
        print(config["title"],config["type"])
    metric, timeline, ips, spikes = [p["config"] for p in panels]
    assert metric["time_range"]==ROLLING and metric["metrics"][0]["operation"]=="count"
    assert timeline["layers"][0]["x"]["suggested_interval"]=="15m"
    terms = ips["layers"][0]["x"]
    assert terms["fields"]==["source_ip"] and terms["limit"]==10 and not terms.get("other_bucket")
    assert spikes["layers"][0]["x"]["suggested_interval"]=="5m"
    assert spikes["layers"][1]["thresholds"][0]["value"]==20
    print("http://127.0.0.1:5601/app/dashboards#/view/"+uid)
    if export:
        raw = api("saved_objects/_export",dict(objects=[dict(type="dashboard",id=uid)],includeReferencesDeep=True))
        objects = [json.loads(line) for line in raw.splitlines()]
        assert objects[-1]["missingRefCount"]==0
        assert {(o["type"],o["id"]) for o in objects[:-1]}=={("dashboard",uid),("index-pattern",view["id"])}
        assert not any(v and v.encode() in raw for v in env.values())
        assert not any(k in raw for k in (b'created_by',b'updated_by',b'Authorization',b'password'))
        EXPORT.parent.mkdir(exist_ok=True,parents=True)
        EXPORT.write_bytes(raw)
        print(EXPORT, objects[-1])


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser()
    parser.add_argument("action",choices=["setup","verify","export"],default="verify",nargs="?")
    action = parser.parse_args().action
    if action=="setup":
        setup(ROLLING)
    verify(action=="export")
