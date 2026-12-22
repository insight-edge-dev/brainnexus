<#
.SYNOPSIS
  BRAIN NEXUS developer commands for Windows PowerShell. Forwards every argument to ./dev.sh via Git Bash,
  so PowerShell, Git Bash and Linux run exactly the same logic.

.EXAMPLE
  .\dev.ps1 up
  .\dev.ps1 config check
  .\dev.ps1 test backend
  .\dev.ps1 workers start          # local core + media Temporal workers (Mission 38 lane H)
  .\dev.ps1 idp env --check        # validate .run/idp.env (names only)
  .\dev.ps1 worktree setup         # lane worktree: backend .venv + node_modules junction
  .\dev.ps1 selftest               # offline dev.sh self-test

  Requires Git for Windows (bash.exe). Never prints secrets (dev.sh does not).
#>
$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $MyInvocation.MyCommand.Path

$candidates = @(
  (Join-Path $env:ProgramFiles 'Git\bin\bash.exe'),
  (Join-Path ${env:ProgramFiles(x86)} 'Git\bin\bash.exe'),
  (Join-Path $env:LOCALAPPDATA 'Programs\Git\bin\bash.exe')
)
$bash = $candidates | Where-Object { $_ -and (Test-Path $_) } | Select-Object -First 1
if (-not $bash) {
  $cmd = Get-Command bash.exe -ErrorAction SilentlyContinue
  # Skip the WSL launcher in System32: it would run a different Linux userland.
  if ($cmd -and $cmd.Source -notlike '*\System32\*') { $bash = $cmd.Source }
}
if (-not $bash) {
  Write-Error 'Git Bash (bash.exe) not found. Install Git for Windows, or run ./dev.sh from Git Bash.'
  exit 1
}

Push-Location $root
try {
  & $bash ./dev.sh @args
  exit $LASTEXITCODE
} finally {
  Pop-Location
}
