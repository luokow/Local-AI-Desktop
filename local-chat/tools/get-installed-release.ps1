function Get-LocalAiInstalledRelease {
    [CmdletBinding()]
    param(
        [string]$UninstallKey = 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Uninstall\{D7E1A7C6-424E-498B-A53E-0137CE1C5920}_is1'
    )

    $recordedLocation = Get-ItemPropertyValue -LiteralPath $UninstallKey -Name InstallLocation -ErrorAction SilentlyContinue
    $uninstallLocation = if (-not [string]::IsNullOrWhiteSpace($recordedLocation)) {
        [IO.Path]::GetFullPath($recordedLocation)
    } else {
        ''
    }
    $roots = @()
    if ($uninstallLocation) {
        $roots += $uninstallLocation
    }
    $roots += Join-Path ([Environment]::GetFolderPath('LocalApplicationData')) 'Programs\Local AI'

    foreach ($root in $roots | Select-Object -Unique) {
        if ([string]::IsNullOrWhiteSpace($root)) { continue }
        $executable = Join-Path $root 'QwenLocalChat.WinUI.exe'
        if (-not (Test-Path -LiteralPath $executable -PathType Leaf)) { continue }
        $file = Get-Item -LiteralPath $executable
        if ($file.VersionInfo.ProductName -ne 'Local AI') { continue }
        [pscustomobject]@{
            Executable = $file.FullName
            InstallLocation = $file.DirectoryName
            Version = $file.VersionInfo.ProductVersion
            Source = if ($root -eq $uninstallLocation) { 'InnoUninstallKey' } else { 'DefaultInstallPath' }
        }
        return
    }
}
