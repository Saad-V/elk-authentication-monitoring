# Zetavion | Authentication monitoring with Elastic Stack

Run a local foundation for the log monitoring assessment. M2 ingests synthetic authentication events. M3 classifies login outcomes. No alert rules are configured.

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

Open [Dev Tools](http://127.0.0.1:5601/app/dev_tools#/console), paste [the query file](queries/authentication-analysis.http), then run individual requests with Ctrl+Enter. The analysis script runs the same requests and computes sliding peaks from ordered Elasticsearch results. Keep the PowerShell verification commands above for the complete default dataset.

The December 2026 sample had 10,000 events with 1,500 failures, 8,500 successes and zero unclassified. All documents moved from version 2 to 3 during M3. Query 6 alone uses the preceding 24 hours at execution time. Older samples eventually return zero there. Use the full dataset for reconciliation.

Fixed UTC five-minute buckets include the start and exclude the end. Across all IPs, nine buckets reached 20 failures, forming three adjacent-bucket groups. The peaks were 160 at December 29 11:20, 150 at December 29 19:20 and 154 at December 30 03:20 UTC. The other 280 buckets averaged 2.05 failures including empty buckets. The first and last buckets may be partial.

The per-IP fixed maximum was 9. Sliding windows (t minus five minutes, t] ending at each failure reached 10. Removing events in the nine busy buckets gave a background sliding maximum of 3 per IP. Five or more failures per IP in five minutes is a useful sample threshold. It was reached by 44 of 50 IPs across the bursts, so it is broad. This comparison uses synthetic data and defines background by observed volume. It does not establish a production false-positive rate.
