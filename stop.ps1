<#
.SYNOPSIS
  Stop the local OCR Document Reader servers started by run.ps1 (ports 8000/3000).
#>
foreach ($port in @(8000, 3000)) {
  $conns = Get-NetTCPConnection -LocalPort $port -State Listen -ErrorAction SilentlyContinue
  foreach ($c in $conns) {
    $proc = Get-Process -Id $c.OwningProcess -ErrorAction SilentlyContinue
    if ($proc) {
      Write-Host "Stopping PID $($proc.Id) ($($proc.ProcessName)) on port $port"
      Stop-Process -Id $proc.Id -Force -ErrorAction SilentlyContinue
    }
  }
}
Write-Host "Done. (Ollama on port 11434 is left running.)"
