<#
.SYNOPSIS
  Deploys the shared VPC alone (00), or a version 01, 02, 03, or several in parallel (for the race).
  Run it 30 minutes before class: creating a Multi-AZ database takes 15 to 25 minutes.

.DESCRIPTION
  1. The shared network first (00-vpc-features-bootstrap, stack quick-demo-rds-00-vpc): one VPC
     for all versions, created once, then imported by them. Nothing to do if it already exists.
  2. Then the versions, in parallel. The DB007 agent (agent\db007_agent.py) is compressed and
     injected into the user data of each template: one single source for all versions.
  -Version is required (no default, so nothing starts by accident):
     00 (the shared VPC only) | 01 | 02 | 03 | both (01+02) | all (01+02+03)

.EXAMPLE
  .\scripts\deploy.ps1 -Version 00 -AwsProfile main -Region eu-west-1
  .\scripts\deploy.ps1 -Version all -AwsProfile main -Region eu-west-1
#>
param(
    [ValidateSet('00', '01', '02', '03', 'both', 'all')][string]$Version,
    [string]$AwsProfile = '',
    [string]$Region = ''
)
if (-not $Version) {
    Write-Host 'Usage: .\scripts\deploy.ps1 -Version 00|01|02|03|both|all [-AwsProfile P] [-Region R]'
    Write-Host '  00 = the shared VPC only. 01, 02, 03 = one version (the VPC is created first if needed).'
    Write-Host '  both = 01 + 02. all = 01 + 02 + 03 (the race).'
    exit 1
}
$ErrorActionPreference = 'Continue'   # native commands: exit codes are checked explicitly
$root = Split-Path -Parent $PSScriptRoot

$profileArgs = @(); if ($AwsProfile) { $profileArgs = @('--profile', $AwsProfile) }
if (-not $Region) { $Region = (& aws configure get region @profileArgs) }
if (-not $Region) { Write-Host 'No Region found: use -Region' -ForegroundColor Red; exit 1 }

$network = 'quick-demo-rds-00-vpc'
$all = @(
    @{ Dir = '01-standby-multi-az'; Stack = 'quick-demo-rds-01-standby' },
    @{ Dir = '02-multi-az-db-cluster'; Stack = 'quick-demo-rds-02-cluster' },
    @{ Dir = '03-aurora-postgresql'; Stack = 'quick-demo-rds-03-aurora' }
)
$targets = switch ($Version) {
    '00' { @() }
    '01' { @($all[0]) } '02' { @($all[1]) } '03' { @($all[2]) }
    'both' { @($all[0], $all[1]) } 'all' { $all }
}

# --- 1. The shared network (about 1 minute the first time) ------------------------------------
"Deploying $network (00-vpc-features-bootstrap, shared VPC) in $Region..."
$output = & aws @profileArgs --region $Region cloudformation deploy `
    --template-file (Join-Path $root '00-vpc-features-bootstrap\template.yaml') `
    --stack-name $network --no-fail-on-empty-changeset 2>&1 | ForEach-Object { "$_" } | Out-String
if ($LASTEXITCODE -ne 0) {
    Write-Host "== ${network}: FAILED" -ForegroundColor Red
    $output
    "   Details: CloudFormation console > $network > Events"
    exit 1
}
"== ${network}: ready"
if ($Version -eq '00') {
    & aws @profileArgs --region $Region cloudformation describe-stacks --stack-name $network `
        --query 'Stacks[0].Outputs[].[OutputKey,OutputValue]' --output text | ForEach-Object { "   $_" }
    "`nShared VPC only. Next: .\scripts\deploy.ps1 -Version 01 (or 02, 03, both, all)"
    exit 0
}

# --- 2. The versions, in parallel ---------------------------------------------------------------
# Agent: gzip + base64, injected in place of the placeholder
$bytes = [IO.File]::ReadAllBytes((Join-Path $root 'agent\db007_agent.py'))
$buffer = New-Object IO.MemoryStream
$gzip = New-Object IO.Compression.GZipStream($buffer, [IO.Compression.CompressionLevel]::Optimal)
$gzip.Write($bytes, 0, $bytes.Length); $gzip.Close()
$agent = [Convert]::ToBase64String($buffer.ToArray())

$work = Join-Path ([IO.Path]::GetTempPath()) ("db007-" + [guid]::NewGuid())
New-Item -ItemType Directory -Path $work | Out-Null
$jobs = foreach ($t in $targets) {
    $file = Join-Path $work "$($t.Dir).yaml"
    $text = (Get-Content -Raw (Join-Path $root "$($t.Dir)\template.yaml")).Replace('__DB007_AGENT_B64GZ__', $agent)
    [IO.File]::WriteAllText($file, $text)
    Write-Host "Deploying $($t.Stack) ($($t.Dir)) in $Region..."   # Write-Host: not part of $jobs
    Start-Job -Name $t.Stack -ArgumentList $AwsProfile, $Region, $file, $t.Stack, $network -ScriptBlock {
        param($p, $r, $f, $s, $n)
        $a = @('--region', $r); if ($p) { $a += @('--profile', $p) }
        & aws @a cloudformation deploy --template-file $f --stack-name $s `
            --capabilities CAPABILITY_IAM --no-fail-on-empty-changeset `
            --parameter-overrides "NetworkStackName=$n" 2>&1 | ForEach-Object { "$_" } | Out-String
        "EXIT=$LASTEXITCODE"
    }
}
'Creating the database(s): 15 to 25 minutes. Time for a coffee.'

$failed = $false
foreach ($job in ($jobs | Wait-Job)) {
    $output = (Receive-Job $job) -join "`n"
    if ($output -match 'EXIT=0') {
        "`n== $($job.Name): ready"
        & aws @profileArgs --region $Region cloudformation describe-stacks --stack-name $job.Name `
            --query 'Stacks[0].Outputs[].[OutputKey,OutputValue]' --output text | ForEach-Object { "   $_" }
    } else {
        $failed = $true
        Write-Host "`n== $($job.Name): FAILED" -ForegroundColor Red
        $output
        "   Details: CloudFormation console > $($job.Name) > Events"
    }
    Remove-Job $job
}
Remove-Item -Recurse -Force $work
"`nThe agent finishes installing about 2 minutes after the stack. Then: SessionManagerUrl > db007 status"
if ($failed) { exit 1 }
