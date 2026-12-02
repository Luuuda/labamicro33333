# ЛР9: серія HTTP-запитів і підрахунок, який екземпляр обробив кожен з них.
# Приклади:  .\lab9\requests.ps1                       — 30 запитів через nginx
#            .\lab9\requests.ps1 -Count 60
#            .\lab9\requests.ps1 -Url http://localhost:8001/   — напряму в app1, без балансування
param(
  [string]$Url = "http://localhost:8088/",
  [int]$Count = 30
)
$stats = @{}; $fail = 0; $order = @()
$sw = [Diagnostics.Stopwatch]::StartNew()
for ($i = 1; $i -le $Count; $i++) {
  try {
    $r = Invoke-RestMethod -Uri $Url -TimeoutSec 5
    $id = $r.instance
    $stats[$id] = 1 + [int]$stats[$id]
    $order += $id
  } catch {
    $fail++
    $order += "ERR"
  }
}
$sw.Stop()
Write-Host "`nАдреса: $Url   запитів: $Count   час: $([math]::Round($sw.Elapsed.TotalSeconds,1)) с" -ForegroundColor Cyan
Write-Host "Порядок: $($order[0..([math]::Min(14,$order.Count-1))] -join ' -> ') ..."
$stats.GetEnumerator() | Sort-Object Name | ForEach-Object {
  [pscustomobject]@{ Instance = $_.Name; Requests = $_.Value; Share = "{0:P0}" -f ($_.Value / $Count) }
} | Format-Table -AutoSize
if ($fail) { Write-Host "Помилок: $fail" -ForegroundColor Red } else { Write-Host "Помилок: 0" -ForegroundColor Green }
