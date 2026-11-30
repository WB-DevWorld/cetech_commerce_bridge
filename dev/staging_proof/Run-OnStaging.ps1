# For the Commerce Bridge session, and only on Frank's word for this run: the sending sheet against the staging shop.
# Runs the sheet from a laptop site, with the key the key tool holds as staging-shop-rw. The key goes into
# the docker command's environment only (docker exec -e NAME passes it on without writing it anywhere),
# and the runner puts it into the run's Store Connection and empties those boxes again at the end.
# Nothing here prints the key.
#
#   powershell -NoProfile -ExecutionPolicy Bypass -File Run-OnStaging.ps1 -IHaveFranksWord -Evidence "<folder>"
#     [-Container cb-sending] [-Site cbsend.localhost] [-Lines "1,2,3"]
param(
  [switch]$IHaveFranksWord,
  [Parameter(Mandatory = $true)][string]$Evidence,
  [string]$Container = 'cb-sending',
  [string]$Site = 'cbsend.localhost',
  [string]$Lines = ''
)
$ErrorActionPreference = 'Stop'
if (-not $IHaveFranksWord) {
  Write-Host 'Refused: a run against the staging shop needs -IHaveFranksWord, given only when Frank has said yes to this run.'
  exit 2
}
if (-not $Site.EndsWith('.localhost')) { Write-Host 'Refused: only a laptop site (*.localhost).'; exit 2 }
if ($Lines -notmatch '^[0-9,]*$') { Write-Host 'Refused: -Lines takes line numbers and commas only.'; exit 2 }
# The key tool sits in the project folder's _key_entry, some folders above this script.
$tool = $null
$folder = $PSScriptRoot
while ($folder -and -not $tool) {
  $try = Join-Path $folder '_key_entry\Use-CetechKey.ps1'
  if (Test-Path $try) { $tool = $try }
  $folder = Split-Path $folder -Parent
}
if (-not $tool) { Write-Host 'Refused: the key tool (_key_entry\Use-CetechKey.ps1) was not found above this folder.'; exit 2 }
$bench = '/home/frappe/frappe-bench'
$linesArg = ''
if ($Lines) { $linesArg = " --lines $Lines" }
$inner = "docker exec -e CETECH_CONSUMER_KEY -e CETECH_CONSUMER_SECRET -e CETECH_SHOP_URL $Container bash -c ""cd $bench/sites && ../env/bin/python ../apps/cetech_commerce_bridge/dev/staging_proof/run_sending_sheet.py --site $Site --staging --i-have-franks-word$linesArg"""
# Called in this shell, not through a second powershell: handed to a new one, the quotes inside $inner are lost.
& $tool -Name staging-shop-rw -EnvVar CETECH_CONSUMER_SECRET -Command $inner
$code = $LASTEXITCODE
$run = "$(docker exec $Container bash -c "ls -1d $bench/sites/$Site/private/staging_proof/*_staging 2>/dev/null | tail -1")".Trim()
if ($run) {
  New-Item -ItemType Directory -Force -Path $Evidence | Out-Null
  docker cp "${Container}:$run" $Evidence
  Write-Host ('Evidence copied to ' + (Join-Path $Evidence (Split-Path $run -Leaf)))
}
exit $code
