param([Parameter(Mandatory)][string]$Namespace, [string]$Context, [switch]$UseService)
$ErrorActionPreference = "Stop"
$ctx = @()
if ($Context) { $ctx = @("--context=$Context") }
$pods = (kubectl @ctx -n $Namespace get pods -l app=payments -o json | ConvertFrom-Json).items
$ips = @($pods | Where-Object {
    $_.status.phase -eq 'Running' -and $_.status.containerStatuses[0].ready -and !$_.metadata.deletionTimestamp
} | ForEach-Object { $_.status.podIP } | Sort-Object)
if ($ips.Count -lt 1) { throw "Aucun Pod Payments disponible" }
$servers = for ($i = 0; $i -lt $ips.Count; $i++) {
    "server $($ips[$i]):8085 weight=$($ips.Count - $i) max_fails=1 fail_timeout=5s;"
}
if ($UseService) { $servers = @("server payments:8085;") }
$config = @"
upstream replicas {
    $($servers -join [Environment]::NewLine)
}
server {
    listen 8080;
    location / {
        proxy_pass http://replicas;
        add_header X-Payments-Pod `$upstream_addr always;
    }
}
"@
@{apiVersion="v1"; kind="ConfigMap"; metadata=@{name="payments-nginx"}; data=@{"default.conf"=$config}} | ConvertTo-Json -Depth 4 | kubectl @ctx -n $Namespace apply -f -
if ($LASTEXITCODE) { throw "ConfigMap invalide" }
kubectl @ctx -n $Namespace apply -f "$PSScriptRoot/nginx.yaml"
if ($LASTEXITCODE) { throw "Déploiement NGINX impossible" }
kubectl @ctx -n $Namespace rollout restart deployment/payments-nginx
if ($LASTEXITCODE) { throw "Redémarrage NGINX impossible" }
kubectl @ctx -n $Namespace rollout status deployment/payments-nginx --timeout=240s
if ($LASTEXITCODE) { throw "NGINX indisponible" }
