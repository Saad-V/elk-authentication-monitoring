# Zetavion | Authentication monitoring with Elastic Stack

Run a local foundation for the log monitoring assessment. M2 ingests synthetic authentication events. M3 classifies login outcomes. M4 adds a four-panel Kibana dashboard. M5 adds one per-IP failed-login rule.

## Architecture

All three official docker.elastic.co images use **9.6.0** with the free Basic license. Compose provides one private project network and service DNS. Published ports bind only to 127.0.0.1.

- Browser -> HTTP 5601 -> Kibana -> HTTPS elasticsearch:9200 -> single Elasticsearch node -> named data volume.
- A one-shot certificates job creates a local CA and server certificate with elasticsearch-certutil. The CA signing key lives only in temporary memory. The server key stays in the server volume. Kibana trusts the public CA in the trust volume.
- Once Elasticsearch accepts authenticated health queries, setup sets the built-in kibana_system password and exits. Kibana uses that identity. Stable session, reporting and saved-object keys plus API keys prepare Kibana for future alerting.
- Python 3.11 -> data/auth.jsonl -> read-only directory mount /samples -> Logstash file input and JSON codec -> date filter -> HTTPS elasticsearch:9200/zetavion-auth-logs. Logstash exposes its monitoring API on 9600.

| Service | Memory cap | Heap setting |
| --- | ---: | ---: |
| Elasticsearch | 2304 MiB | 1 GiB JVM |
| Kibana | 1664 MiB | 1024 MiB Node old space |
| Logstash | 1152 MiB | 512 MiB JVM |

The running caps total 5 GiB. Actual use varies. The two short-lived jobs run before Kibana.

## Windows setup

Use Windows 11, Windows PowerShell 5.1 and Docker Desktop with WSL2 Linux containers. This machine provides 7.46 GiB to Docker with Engine 29.10.2 and Compose 5.8.1. Run from the repository root.

~~~powershell
# First installation or M1 upgrade. Existing values are preserved.
powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\init.ps1

python scripts/generate_logs.py
docker compose config --quiet
docker compose pull
docker compose up -d --wait --wait-timeout 420
docker compose ps -a
docker compose cp elasticsearch:/usr/share/elasticsearch/config/trust/ca.crt ./ca.crt
# Allow indexing to finish before checking the dataset.
python scripts/verify_ingestion.py
powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\verify.ps1
docker compose stats --no-stream
~~~

The initializer fills the blank fields in .env.example with independent random 256-bit hex values in an ignored .env and only adds missing entries. Keep a private backup. For local administration open http://127.0.0.1:5601 and sign in as elastic using ELASTIC_PASSWORD from .env. Keep .env, full Compose output and Docker inspection data private. Docker administrators can read environment variables.

## Lifecycle and troubleshooting

~~~powershell
docker compose stop -t 60
docker compose up -d --wait --wait-timeout 420
docker compose logs --tail 50 elasticsearch kibana logstash
docker compose down   # removes project containers and network, retains named volumes
~~~

- Expect certificates and setup to exit with code 0. Allow several minutes on cold starts. Compare ClusterUUID from verify.ps1 before and after startup. Green means all shards are allocated. Yellow is expected with the three unassigned threat intelligence replicas observed on this single node. Check that UnassignedPrimaries is zero. The script also checks the authenticated alerting health API over loopback HTTP.
- For 401 errors restore the original .env. Changing the bootstrap password does not reset an existing data volume. Losing encryption keys can make saved secrets unreadable.
- To validate host HTTPS, copy the public CA and use curl with an interactive password prompt. Windows Schannel uses best-effort revocation checks because the local CA has no revocation service. CA and hostname verification remain enabled.

~~~powershell
docker compose cp elasticsearch:/usr/share/elasticsearch/config/trust/ca.crt ./ca.crt
curl.exe --ssl-revoke-best-effort --cacert ./ca.crt -u elastic https://127.0.0.1:9200/_cluster/health
~~~

- For TLS errors check the system clock and certificate validity. Keep server and trust volumes together. Plan certificate renewal before expiry.
- For exit 137 check Docker memory pressure. For port conflicts check local listeners on 9200, 5601 and 9600.
- Trusted workstation only. Kibana HTTP sessions and the unauthenticated Logstash API lack TLS. Elasticsearch transport uses TLS, is unpublished and single-node. Do not expose these ports remotely. Named volumes provide persistence without redundancy or backups.

[Elastic HTTPS guidance](https://www.elastic.co/docs/deploy-manage/security/set-up-basic-security-plus-https) | [Alerting prerequisites](https://www.elastic.co/docs/explore-analyze/alerting/alerts/alerting-setup)





## Synthetic batch

Python 3.11.9 uses only the standard library. The generator is offline. Defaults are seed 42, 10,000 chronological events over the preceding 24 hours, 25 users and 50 documentation IPs. Of 1,500 failures, 900 fall into three ten-minute bursts roughly 3, 11 and 19 hours before the reference time. Each UTF-8 line is one object.

~~~json
{"timestamp":"2026-12-29T06:26:47.851Z","username":"user13","source_ip":"198.51.100.11","action":"login","status":"failure","reason":"expired_password","service":"sample-portal","event_id":"sample-000002"}
~~~

For reproducible experiments use a separate path. Custom counts round the failure share to the nearest 15% of the total. Smaller sets may contain fewer distinct users or IPs.

~~~powershell
python scripts/generate_logs.py --count 100 --seed 7 --reference 2026-12-30T00:00:00Z --output data/test.jsonl
~~~

Setup creates the index if absent using logstash/config/index.json (one primary, zero replicas). It provisions zetavion_writer with cluster monitor for connectivity and index privileges only on this index. Logstash verifies the server CA and hostname. Both timestamp and @timestamp are dates, source_ip is ip and the remaining sample fields are keywords for exact filtering and aggregation. The date filter copies simulated UTC time into @timestamp. Malformed events are excluded and logged as Rejected sample. Unmapped metadata remains in _source.

## Replay and regeneration

File input read mode starts at the beginning. Normally sincedb persists file identities and offsets. Here /dev/null discards checkpoints on restart and the completion action leaves the file intact. Each restart rereads the batch. Elasticsearch index actions replace documents with the same event_id. IDs identify chronological slots in one sample, so a fresh default batch replaces those same 10,000 slots. A smaller batch leaves higher slots in place. Keep custom sizes outside auth.jsonl. This is a sample snapshot, not append-only history.

For identical replay run docker compose restart logstash. For new data use the sequence below. Stopping first avoids stale Windows file handles. The generator atomically replaces the file inside the mounted directory.

~~~powershell
docker compose stop logstash
python scripts/generate_logs.py
docker compose up -d --no-deps --wait logstash
(Invoke-RestMethod http://127.0.0.1:9600/_node/stats/pipelines/main).pipelines.main.events
python scripts/verify_ingestion.py
~~~

Wait for 10,000 output events and index refresh. Readiness alone does not guarantee completion. Verification checks the default file against all documents using _count, _mapping, _settings and paginated _search sorted by event_id. No rolling time filter applies. For independent checks in Kibana Dev Tools run

~~~text
GET zetavion-auth-logs/_count
GET zetavion-auth-logs/_mapping
GET zetavion-auth-logs/_search
{
  "size": 0,
  "aggs": {
    "statuses": {"terms": {"field": "status"}},
    "users": {"terms": {"field": "username", "size": 100}},
    "addresses": {"terms": {"field": "source_ip", "size": 100}},
    "first": {"min": {"field": "@timestamp"}},
    "last": {"max": {"field": "@timestamp"}}
  }
}
~~~

For missing events check docker compose logs logstash for Rejected sample, permission or mapping errors. Check the mounted path with docker compose exec logstash wc -l /samples/auth.jsonl. For writer authentication errors run init.ps1 and the full Compose startup again. For Python certificate errors repeat the CA copy command above.

## M3 | Login analysis

The JSON codec preserves the original record. The date filter sets @timestamp from the UTC timestamp. The filter checks for eight nonblank string fields and a valid source IP before applying exact, case-sensitive conditions. The action identifies the operation and status identifies its outcome. A failed logout or a reason containing password text cannot establish a failed login.

| action | status | auth_result |
| --- | --- | --- |
| login | failure | failed_login |
| login | success | successful_login |
| Other or incomplete | Any | unclassified |

The filter replaces auth_result so it stays scalar. The index maps it as keyword for term queries and aggregations. The existing output rejects JSON and date parse failures or missing IDs with diagnostics. Invalid values can also fail Elasticsearch mapping validation.

Raw event and processed source excerpt, respectively

~~~json
{"event_id":"sample-000002","timestamp":"2026-12-29T06:26:47.851Z","username":"user13","source_ip":"198.51.100.11","action":"login","status":"failure","reason":"expired_password","service":"sample-portal"}
~~~

~~~json
{"event_id":"sample-000002","timestamp":"2026-12-29T06:26:47.851Z","@timestamp":"2026-12-29T06:26:47.851Z","username":"user13","source_ip":"198.51.100.11","action":"login","status":"failure","reason":"expired_password","service":"sample-portal","auth_result":"failed_login"}
~~~

Fresh installs use the updated index.json. For an existing M2 index only, apply this additive mapping in Kibana Dev Tools before replay. This step has already run on the current machine.

~~~text
PUT zetavion-auth-logs/_mapping
{"properties":{"auth_result":{"type":"keyword"}}}
~~~

Validate a changed configuration before using the restart command in the replay section. The optional isolated test uses stdin and stdout in a separate Logstash process with temporary state inside the running container.

~~~powershell
docker compose exec -T -e LS_JAVA_OPTS="-Xms128m -Xmx256m" logstash bin/logstash --path.data /tmp/m3check -t -f /usr/share/logstash/pipeline/logstash.conf
python scripts/test_filter.py
python scripts/verify_ingestion.py
python scripts/analyze_auth.py
~~~

Open [Dev Tools](http://127.0.0.1:5601/app/dev_tools#/console), paste [the query file](../queries/authentication-analysis.http), then run individual requests with Ctrl+Enter. The analysis script runs the same requests and computes sliding peaks from ordered Elasticsearch results. Keep the PowerShell verification commands above for the complete default dataset.

The December 2026 sample had 10,000 events with 1,500 failures, 8,500 successes and zero unclassified. All documents moved from version 2 to 3 during M3. Query 6 alone uses the preceding 24 hours at execution time. Older samples eventually return zero there. Use the full dataset for reconciliation.

Fixed UTC five-minute buckets include the start and exclude the end. Across all IPs, nine buckets reached 20 failures, forming three adjacent-bucket groups. The peaks were 160 at December 29 11:20, 150 at December 29 19:20 and 154 at December 30 03:20 UTC. The other 280 buckets averaged 2.05 failures including empty buckets. The first and last buckets may be partial.

The per-IP fixed maximum was 9. Sliding windows (t minus five minutes, t] ending at each failure reached 10. Removing events in the nine busy buckets gave a background sliding maximum of 3 per IP. Five or more failures per IP in five minutes is a useful sample threshold. It was reached by 44 of 50 IPs across the bursts, so it is broad. This comparison uses synthetic data and defines background by observed volume. It does not establish a production false-positive rate.

## M4 | Authentication Security Monitoring

[Open the local dashboard](http://127.0.0.1:5601/app/dashboards#/view/1b040cf4-4e9d-4b02-aea4-9849fc90da4f) or find Authentication Security Monitoring under Dashboards in the default space. Sign in using the M1 instructions. If an import changes the ID, use the link printed by the verification script.

The Zetavion Authentication Logs data view targets zetavion-auth-logs with @timestamp as the time field. Each inline Lens panel uses the KQL filter `auth_result: "failed_login"` and counts documents. Clear extra search filters before comparing with Elasticsearch.

| Panel | Reading the chart |
| --- | --- |
| Failed Logins &#124; Last 24 Hours | Independent now-24h to now metric, including when the dashboard is set to a historical range |
| Failed Authentication Activity Over Time | Area chart with empty buckets included, 15-minute intervals |
| Top 10 Source IP Addresses | Descending source_ip counts with value labels and no Other bucket |
| Authentication Failure Spikes | Five-minute vertical bars with a dashed red reference at 20 across all addresses |

The final dashboard opens on Last 24 hours. Refresh recalculates the rolling window. The charts follow the time picker. Lens used fixed 15m and 5m intervals in both tested 24-hour ranges. Lens can increase suggested intervals for longer ranges. The spike chart uses a single gold series and a labeled red line because the data-view XY metric color is static. The original background reached 7 per five minutes, while busy buckets started at 46. The line at 20 separates these groups. It is independent of the M5 per-IP rule. The line itself does not trigger alerts.

### Setup and recovery

Use the repository root after M1-M3 setup, including the local CA copy. For a fresh stack, choose either setup or importing the saved objects. Setup creates the data view if missing and updates a matching project dashboard by title and description. It replaces its panel configuration, so export any local edits first. Verify and export leave Kibana unchanged.

~~~powershell
python scripts/dashboard.py setup
python scripts/dashboard.py verify
python scripts/dashboard.py export
~~~

To restore, open Stack Management > Saved Objects > Import and select [the unmodified NDJSON](../kibana/exports/authentication-security-monitoring.ndjson). It contains one dashboard with four inline panels and one data view. Elasticsearch data is separate. Do not create copies. Review conflicts and overwrite only the matching project objects, or cancel and use setup. Verify after import. To export manually, select the dashboard in Saved Objects and include related objects. The scripts use the official [Dashboards API](https://www.elastic.co/docs/api/kibana/group/endpoint-dashboards) and [saved object export](https://www.elastic.co/docs/api/kibana/operation/operation-post-saved-objects-export).

### Refresh before a demo

If the static sample has aged out, replace its existing 10,000 slots with a new batch. Do not change the service credentials or delete the index. Run the following commands one at a time and stop on errors.

~~~powershell
docker compose stop -t 60 logstash
python scripts/generate_logs.py --seed 42
docker compose up -d --no-deps --wait --wait-timeout 420 logstash
(Invoke-RestMethod http://127.0.0.1:9600/_node/stats/pipelines/main).pipelines.main.events
# Wait for 10,000 output events and index refresh.
python scripts/verify_ingestion.py
python scripts/analyze_auth.py
python scripts/dashboard.py verify
python scripts/compare_dashboard.py
~~~

Refresh Kibana. The complete file has 1,500 failures. For an exact comparison use the UTC bounds in the panel's Inspect > Requests view as arguments to compare_dashboard.py. The browser may display local time. The captures below use UTC and a dark browser preference. No global setting was changed.

### Reproducing the two captures

Both batches use seed 42. To reproduce one, add the corresponding --reference argument to the generation command above. The original reference below was reconstructed at millisecond precision and verified against every original row. The original and refreshed events share IDs and cannot coexist in this sample index.

- [Original historical charts](../kibana/screenshots/historical.png) used --reference 2026-12-30T06:26:37.010Z and the preceding absolute day. The three five-minute peaks were 160, 150 and 154. The independent metric showed 973 at 2026-12-30T15:13:37.486Z. Replaying the historical data today will not freeze that metric.
- [Refreshed rolling dashboard](../kibana/screenshots/rolling.png) used --reference 2026-12-30T15:14:18.890Z. The screenshot window ended 2026-12-30T15:15:41.722Z. One failure had aged out. All four panels used the same window with 1,499 failures, three prominent bursts, nine five-minute buckets at or above 20 and a maximum of 158. The highest source was 203.0.113.2 with 42. Bucket boundaries explain why the peak changed.

~~~powershell
# Recheck the rolling screenshot while the refreshed batch is loaded.
python scripts/compare_dashboard.py 2026-12-29T15:15:41.722Z 2026-12-30T15:15:41.722Z
~~~

## M5 | Repeated Failed Login Attempts

[Open the rule](http://127.0.0.1:5601/app/management/insightsAndAlerting/triggersActions/rule/d8c72f4a-54a7-455b-b164-502b602b5838) in the default space, or use Stack Management > Rules. Choose Alerts, include recovered in the Status selector and expand the time range to cover the test. Open Alert details to see the group and reason. History shows scheduled executions.

The Basic [Index threshold rule](https://www.elastic.co/docs/explore-analyze/alerting/alerts/rule-type-index-threshold) checks zetavion-auth-logs once per minute. It counts documents matching `auth_result: "failed_login"` over the preceding five minutes of @timestamp, grouped by source_ip. Five or more in one group activates an alert on the first qualifying evaluation. Subsequent matches keep it active. It recovers on a check below five. Kibana schedules checks approximately, so transitions can lag event time. No external actions or connectors are configured.

The top 100 groups cover all 50 sample addresses and both fixture addresses. On larger datasets, lower-ranked groups can be missed. The M3 background rolling maximum was three per IP, compared with ten during bursts. Five gave separation on this synthetic sample. Shared networks, expired credentials or repeated typing errors can trigger false positives. Distributed or slow attempts can evade this rule. The dashboard's 20 line is an aggregate visual guide in fixed five-minute buckets. The rule checks overlapping windows independently per IP.

### Setup and verification from PowerShell

Use the existing local credentials, public CA and M1-M4 setup. The portable definition is CONFIG in scripts/alerting.py. Setup uses a fixed ID and project tag, checks for conflicts, updates a changed definition and enables the rule. Status reads Kibana. History reads the default space's stack alert alias for this rule only (latest 100).

~~~powershell
python scripts/alerting.py setup
python scripts/alerting.py status
python scripts/alerting.py history
python -u scripts/test_alert.py run
# After natural recovery, remove only this run's documents.
python scripts/test_alert.py cleanup
python scripts/verify_ingestion.py
python scripts/dashboard.py verify
~~~

Allow several minutes for real scheduled checks. The test starts a temporary stdin Logstash process inside the existing container with the same filter and authenticated output. The source file is untouched. It sends current UTC synthetic login records, never actual login requests. Watch progress in a second terminal with the following commands.

~~~powershell
python scripts/test_alert.py counts
python scripts/alerting.py history
python scripts/verify_ingestion.py --sample-only
~~~

Seven temporary documents use service zetavion-m5-test and unique m5- prefixed IDs. They appear in dashboard counts until cleanup. The ignored data/m5-run.json file contains the run token. Keep it until cleanup, including after interrupted tests. Cleanup checks exact IDs and fixture fields and uses Elasticsearch sequence numbers and primary terms for conditional deletes. It leaves Kibana alert history intact. If interrupted, wait for any in-flight Logstash writes to finish before cleanup.

### Evidence from December 30, 2026 (UTC)

| Scheduled check | Result |
| --- | --- |
| 17:18:53.617 | Four failures and one success from 192.0.2.241 plus one failure from 198.51.100.242. Zero alerts. |
| 17:19:53.667 | A fifth failure from 192.0.2.241 produced one active alert. Kibana recorded its start at 17:19:53.581. |
| 17:20:50.721 and 17:21:50.808 | Same alert remained active, with no new alerts. |
| 17:22:50.747 | One recovery, zero active. Recorded end 17:22:50.713. The first four failures had expired and one remained. |

[Rule settings](../kibana/screenshots/alert-rule.png) | [Active](../kibana/screenshots/alert-active.png) | [Recovered](../kibana/screenshots/alert-recovered.png)
