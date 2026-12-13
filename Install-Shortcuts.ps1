$ErrorActionPreference = 'Stop'
$python = Join-Path $PSScriptRoot '.venv\Scripts\pythonw.exe'
$script = Join-Path $PSScriptRoot 'monitor.py'
$icon = Join-Path $PSScriptRoot 'Mercury.ico'
foreach ($file in @($python,$script,$icon)) {
    if (-not (Test-Path -LiteralPath $file -PathType Leaf)) { throw "Missing $file" }
}
$shell = New-Object -ComObject WScript.Shell
foreach ($place in @('Desktop','Programs','Startup')) {
    $link = Join-Path ([Environment]::GetFolderPath($place)) 'Mercury Monitor.lnk'
    $sc = $shell.CreateShortcut($link)
    if ((Test-Path -LiteralPath $link) -and ($sc.TargetPath -ne $python -or $sc.Arguments -ne ('-B "' + $script + '"'))) {
        throw "Other launcher already exists at $link"
    }
    $sc.TargetPath = $python
    $sc.Arguments = '-B "' + $script + '"'
    $sc.WorkingDirectory = $PSScriptRoot
    $sc.IconLocation = $icon + ',0'
    $sc.Description = 'Mercury Monitor - GPU and VRAM activity on Mercury'
    $sc.Save()
    Write-Output $link
}
