param([int]$Workers=4,[int]$Seconds=120)
$end = (Get-Date).AddSeconds($Seconds)
1..$Workers | ForEach-Object -Parallel {
    while ((Get-Date) -lt $using:end) {
        Invoke-RestMethod http://127.0.0.1:18085/live -TimeoutSec 4 | Out-Null
    }
} -ThrottleLimit $Workers
