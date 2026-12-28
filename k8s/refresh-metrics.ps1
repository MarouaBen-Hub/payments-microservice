# Only for this single-node Docker Desktop setup with the pinned kubelet certificate.
$ErrorActionPreference = 'Stop'
$ctx = @('--context=docker-desktop', '-n', 'kube-system')
$node = kubectl @ctx get node desktop-control-plane -o json | ConvertFrom-Json
$ip = ($node.status.addresses | Where-Object { $_.type -eq 'InternalIP' }).address
$deployment = kubectl @ctx get deployment metrics-server -o json | ConvertFrom-Json
$spec = $deployment.spec.template.spec
if (!$ip -or $spec.hostAliases.Count -ne 1 -or
    $spec.hostAliases[0].hostnames[0] -ne 'desktop-control-plane' -or
    $spec.volumes.configMap.name -notcontains 'desktop-kubelet-public') {
    throw 'Configuration locale de Metrics Server non reconnue.'
}
$old = $spec.hostAliases[0].ip
if ($old -ne $ip) {
    $path = '/spec/template/spec/hostAliases/0/ip'
    $patch = @(@{op='test';path=$path;value=$old}, @{op='replace';path=$path;value=$ip}) | ConvertTo-Json -Compress
    kubectl @ctx patch deployment metrics-server --type=json -p $patch
    if ($LASTEXITCODE) { throw 'Adresse non actualisée' }
    kubectl @ctx rollout status deployment/metrics-server --timeout=120s
    if ($LASTEXITCODE) { throw 'Metrics Server indisponible' }
}
kubectl --context=docker-desktop -n payments-test top pods
