$ErrorActionPreference = 'Stop'
Set-Location $PSScriptRoot
function Get-ElasticJson($path) {
    $json = docker compose exec -T elasticsearch bash -ec ('curl -fsS --cacert config/trust/ca.crt -u elastic:$ELASTIC_PASSWORD https://elasticsearch:9200/' + $path)
    if ($LASTEXITCODE) { throw "Elasticsearch request failed for /$path" }
    $json | ConvertFrom-Json
}
$node = Get-ElasticJson ''
$cluster = Get-ElasticJson '_cluster/health'
$license = Get-ElasticJson '_license'
$kibana = Invoke-RestMethod http://127.0.0.1:5601/api/status
$pipeline = Invoke-RestMethod http://127.0.0.1:9600/_node/pipelines/main
$password = (Get-Content .env | Where-Object { $_ -like 'ELASTIC_PASSWORD=*' }) -replace '^ELASTIC_PASSWORD=', ''
$basic = [Convert]::ToBase64String([Text.Encoding]::ASCII.GetBytes("elastic:$password"))
$alerting = Invoke-RestMethod http://127.0.0.1:5601/api/alerting/_health -Headers @{Authorization="Basic $basic"} -MaximumRedirection 0
if (!$alerting.is_sufficiently_secure -or !$alerting.has_permanent_encryption_key) {
    throw 'Alerting security prerequisites are missing'
}
[pscustomobject]@{
    ClusterUUID = $node.cluster_uuid
    Elasticsearch = $node.version.number
    Health = $cluster.status
    UnassignedPrimaries = $cluster.unassigned_primary_shards
    AlertingKey = $alerting.has_permanent_encryption_key
    Nodes = $cluster.number_of_nodes
    License = $license.license.type
    Kibana = $kibana.status.overall.level
    Logstash = $pipeline.version
    MainWorkers = $pipeline.pipelines.main.workers
}
if ($cluster.status -notin 'green','yellow' -or $kibana.status.overall.level -ne 'available' -or !$pipeline.pipelines.main) {
    throw 'Stack is not ready'
}
