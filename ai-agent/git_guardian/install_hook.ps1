$ErrorActionPreference = "Stop"

$repoRoot = (& git rev-parse --show-toplevel).Trim()
if ($LASTEXITCODE -ne 0 -or -not $repoRoot) {
    throw "Run this script from inside the repository."
}

$guardianDir = Join-Path $repoRoot "ai-agent/git_guardian"
$assignmentPath = Join-Path $guardianDir "assignments.json"
if (-not (Test-Path -LiteralPath $assignmentPath)) {
    throw "Create ai-agent/git_guardian/assignments.json from assignments.example.json and set active_developer first."
}

$hookSource = Join-Path $guardianDir "hooks/post-index-change"
$hookTarget = (& git rev-parse --git-path hooks/post-index-change).Trim()
if ($LASTEXITCODE -ne 0 -or -not $hookTarget) {
    throw "Could not locate this repository's Git hooks directory."
}

Copy-Item -LiteralPath $hookSource -Destination $hookTarget -Force
Write-Output "Installed Git Guardian post-index-change hook."
