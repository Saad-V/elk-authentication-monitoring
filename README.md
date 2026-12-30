# Authentication monitoring with the Elastic Stack

**[Technical report](docs/Report.pdf) · [Architecture diagrams](docs/Architecture.pdf) · [Setup guide](docs/SETUP.md) · [Elasticsearch queries](queries/authentication-analysis.http)**

Five failed logins in five minutes can mean five people mistyped their passwords, or one source is repeatedly failing. This project shows both patterns in Kibana and alerts when a **single IP** reaches five failures.

![Kibana dashboard showing three failure bursts, a 24-hour count, the ten leading source IPs and the spike threshold](kibana/screenshots/rolling.png)

| Synthetic events | Successful logins | Failed logins | Users | Source IPs |
| ---: | ---: | ---: | ---: | ---: |
| 10,000 | 8,500 | 1,500 | 25 | 50 |

The dashboard shows **1,499** failures because one event had already left the rolling 24-hour window. The leading source, `203.0.113.2`, accounted for 42. The three bursts were deliberately generated to make time-based analysis reproducible.

## Reading the dashboard

The upper chart groups failures into 15-minute intervals. The lower chart uses five-minute intervals to show the shape of each burst. Its dashed line marks 20 failures across all IPs. The alert evaluates each IP independently.

<details>
<summary><strong>Historical view</strong> · Why the metric reads 973 while the charts cover all 1,500 failures</summary>

The charts follow the dashboard time picker. The metric has its own rolling 24-hour range. This capture uses the original batch and a historical chart range. At capture time, 513 failures were outside the metric window.

![Historical Kibana view with 973 failures in the independent rolling metric](kibana/screenshots/historical.png)

</details>

## From a log line to an alert

```mermaid
flowchart TD
    A[Python generator] --> B[JSON Lines file]
    B --> C[Logstash validation and classification]
    C --> D[(Elasticsearch)]
    D --> E[Kibana Lens dashboard]
    D --> F[Per-IP threshold rule]
    F --> G[Active and recovered alerts]
```

1. **Generate.** The [Python generator](scripts/generate_logs.py) writes synthetic events using documentation IP ranges. It never attempts a real login.
2. **Classify.** The [Logstash pipeline](logstash/pipeline/logstash.conf) checks the source fields and parses the event time. A valid login with status `failure` becomes `failed_login`. A failed logout stays unclassified.
3. **Replay.** The writer indexes each event over HTTPS using its event ID as the document ID. Replaying the same batch updates matching documents without doubling the count. Regeneration replaces sample history.
4. **Investigate.** The [index mapping](logstash/config/index.json) keeps source addresses as IPs and classifications as keywords. Each panel filters on `auth_result: "failed_login"`.

## Testing the alert boundary

The initial sample peaked at three failures per IP in background windows and ten during bursts. Five was a useful starting point for this simulation. The [Kibana rule](scripts/alerting.py) checks the preceding five minutes once a minute.

| Test input within the window | Observed result |
| --- | --- |
| Four failures and one success from A, one failure from B | Neither IP triggered |
| One more failure from A | One alert for A, `192.0.2.241` |
| The next two evaluations still met the threshold | The alert stayed active without a duplicate |
| Earlier events expired, leaving one failure | Automatic recovery |

<details>
<summary><strong>Rule configuration</strong> · Filter, grouping, threshold and schedule</summary>

![Kibana Index Threshold rule counting five failures per source IP in five minutes](kibana/screenshots/alert-rule.png)

</details>

| Active · 17:19:53 UTC | Recovered · 17:22:50 UTC |
| --- | --- |
| ![Active alert for the primary test IP](kibana/screenshots/alert-active.png) | ![Recovered alert after the count fell below five](kibana/screenshots/alert-recovered.png) |

The alert lasted 2 minutes 57 seconds on 30 December 2026. The first four events entered the window before activation, so they also expired first. The [test harness](scripts/test_alert.py) sends seven temporary records through a separate standard input using the same Logstash filters and output. Cleanup removes only the test records.

## Run locally

Use Docker Desktop with Linux containers, PowerShell and Python 3.11. The three long-running containers have a combined 5 GiB memory limit. Run these commands from the repository root.

```powershell
.\init.ps1
python scripts/generate_logs.py --seed 42
docker compose up -d --wait --wait-timeout 420
docker compose cp elasticsearch:/usr/share/elasticsearch/config/trust/ca.crt ./ca.crt
```

Wait for indexing to finish, then verify the batch and create the dashboard and rule.

```powershell
python scripts/verify_ingestion.py
python scripts/dashboard.py setup
python scripts/dashboard.py verify
python scripts/alerting.py setup
python scripts/alerting.py status
```

Open [local Kibana](http://127.0.0.1:5601) and sign in as `elastic` using the generated password in your local `.env`. Find **Authentication Security Monitoring** under Dashboards. Keep credentials and certificates out of Git.

<details>
<summary><strong>Replay the scheduled alert test</strong> · Allow several minutes for recovery</summary>

```powershell
python -u scripts/test_alert.py run
python scripts/alerting.py history
python scripts/test_alert.py cleanup
python scripts/verify_ingestion.py
```

Inspect the alert before cleanup. The original batch should still contain 10,000 documents afterward. For a stale dashboard, follow [Refresh before a demo](docs/SETUP.md#refresh-before-a-demo).

</details>

## Scope and limitations

- **Local stack.** [Docker Compose](compose.yaml) runs one Elasticsearch node with persistent storage and no replica. Kibana and the Logstash monitoring endpoint use local HTTP. No external notifications are sent.
- **Coverage.** The rule checks the top 100 IP groups. Larger datasets can omit lower-ranked sources, and shared addresses can combine unrelated users.
- **Proposed expansion.** Page two of the [architecture diagrams](docs/Architecture.pdf) shows separate IT and OT clusters with site-local alerting and central search. Only the single-node design was deployed.

[Portable dashboard export](kibana/exports/authentication-security-monitoring.ndjson) · [Full verification and troubleshooting guide](docs/SETUP.md)

Built by [V Muhammed Saad Sabeel](https://saadv.me/) for the Zetavion engineering assessment.
