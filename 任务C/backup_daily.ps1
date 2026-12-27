# Back up campus_library once from PowerShell.
[CmdletBinding()]
param(
    [string]$MySqlDumpPath = "$env:ProgramFiles\MySQL\MySQL Server 8.0\bin\mysqldump.exe",

    [string]$BackupDirectory = (Join-Path $env:LOCALAPPDATA 'CampusLibrary\Backups')
)

$ErrorActionPreference = 'Stop'

$dump = Get-Item -LiteralPath $MySqlDumpPath
if ($dump.PSIsContainer -or $dump.Name -ne 'mysqldump.exe') {
    throw 'MySqlDumpPath must point to mysqldump.exe.'
}

$destination = $ExecutionContext.SessionState.Path.GetUnresolvedProviderPathFromPSPath($BackupDirectory)
[IO.Directory]::CreateDirectory($destination) | Out-Null

$timestamp = Get-Date -Format 'yyyyMMdd_HHmmss'
$runId = [guid]::NewGuid().ToString('N').Substring(0, 8)
$backupFile = Join-Path $destination "campus_library_${timestamp}_${runId}.sql"
$partialFile = "$backupFile.partial"
$dumpArgs = @(
    '--no-defaults'
    '--login-path=library_backup'
    '--default-character-set=utf8mb4'
    '--single-transaction'
    '--skip-lock-tables'
    '--no-tablespaces'
    '--set-gtid-purged=OFF'
    '--routines'
    '--events'
    '--triggers'
    "--result-file=$partialFile"
    'campus_library'
)

try {
    & $dump.FullName @dumpArgs
    if ($LASTEXITCODE -ne 0) {
        throw "mysqldump failed with exit code $LASTEXITCODE."
    }
    if ((Get-Item -LiteralPath $partialFile).Length -eq 0) {
        throw 'mysqldump produced an empty file.'
    }
    [IO.File]::Move($partialFile, $backupFile)
    Write-Output $backupFile
} finally {
    if (Test-Path -LiteralPath $partialFile -PathType Leaf) {
        Remove-Item -LiteralPath $partialFile
    }
}
