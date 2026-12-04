<#
.SYNOPSIS
  Deletes version 01, 02, 03, both (01+02) or all (no final snapshot: DeletionPolicy Delete).
  Then deletes the shared network (stack quick-demo-rds-00-vpc), but only when no version stack
  remains: CloudFormation refuses to delete it while a version still imports its exports.
  -Version is required (no default, so nothing is deleted by accident):
     00 (the shared VPC only, if no version uses it) | 01 | 02 | 03 | both (01+02) | all

.EXAMPLE
  .\scripts\cleanup.ps1 -Version all -AwsProfile main -Region eu-west-1
#>
param(
    [ValidateSet('00', '01', '02', '03', 'both', 'all')][string]$Version,
    [string]$AwsProfile = '',
    [string]$Region = ''
)
if (-not $Version) {
    Write-Host 'Usage: .\scripts\cleanup.ps1 -Version 00|01|02|03|both|all [-AwsProfile P] [-Region R]'
    Write-Host '  00 = the shared VPC only (if no version uses it). 01, 02, 03 = one version.'
    Write-Host '  both = 01 + 02. all = 01 + 02 + 03. The shared VPC goes too once no version remains.'
    exit 1
}
$ErrorActionPreference = 'Continue'
$profileArgs = @(); if ($AwsProfile) { $profileArgs = @('--profile', $AwsProfile) }
if (-not $Region) { $Region = (& aws configure get region @profileArgs) }
if (-not $Region) { Write-Host 'No Region found: use -Region' -ForegroundColor Red; exit 1 }
$a = $profileArgs + @('--region', $Region)

$network = 'quick-demo-rds-00-vpc'
$versionStacks = @('quick-demo-rds-01-standby', 'quick-demo-rds-02-cluster', 'quick-demo-rds-03-aurora')
$stacks = switch ($Version) {
    '00' { @() }
    '01' { @($versionStacks[0]) }
    '02' { @($versionStacks[1]) }
    '03' { @($versionStacks[2]) }
    'both' { @($versionStacks[0], $versionStacks[1]) }
    'all' { $versionStacks }
}

# True if the stack exists. Any error other than "does not exist" counts as "exists" (safe side).
function Test-StackExists([string]$Name) {
    $out = & aws @a cloudformation describe-stacks --stack-name $Name `
        --query 'Stacks[0].StackStatus' --output text 2>&1 | Out-String
    if ($LASTEXITCODE -eq 0) { return $true }
    return -not ($out -match 'does not exist')
}

# --- 1. The versions, in parallel ---------------------------------------------------------
foreach ($stack in $stacks) {
    "Deleting $stack..."
    & aws @a cloudformation delete-stack --stack-name $stack
}
foreach ($stack in $stacks) {
    & aws @a cloudformation wait stack-delete-complete --stack-name $stack
    if ($LASTEXITCODE -eq 0) { "$stack deleted" } else { "${stack}: deletion failed, see the CloudFormation console" }
}

# --- 2. The shared network, last, if no version uses it anymore ----------------------------
$remaining = @($versionStacks | Where-Object { Test-StackExists $_ })
if ($remaining.Count -gt 0) {
    "$network kept: still imported by $($remaining -join ', ')"
    if ($Version -eq '00') { '   Delete those versions first (e.g. -Version all deletes everything).' }
} elseif (Test-StackExists $network) {
    "Deleting $network (shared VPC)..."
    & aws @a cloudformation delete-stack --stack-name $network
    & aws @a cloudformation wait stack-delete-complete --stack-name $network
    if ($LASTEXITCODE -eq 0) { "$network deleted" } else { "${network}: deletion failed, see the CloudFormation console" }
} elseif ($Version -eq '00') {
    "${network}: nothing to delete"
}
