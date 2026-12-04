param([Parameter(Mandatory = $true)][string]$Out)

# Clipboard image grabber.
# Returns 0 and writes PNG on success, 2 when there is no image, 1 on error.
# NOTE: keep this file ASCII-only. Windows PowerShell 5.1 reads .ps1 as ANSI,
#       non-ASCII comments break parsing when launched with -File.
Add-Type -AssemblyName System.Windows.Forms
Add-Type -AssemblyName System.Drawing

try {
    if (-not [System.Windows.Forms.Clipboard]::ContainsImage()) {
        Write-Output "NOIMAGE"
        exit 2
    }
    $img = [System.Windows.Forms.Clipboard]::GetImage()
    if ($null -eq $img) {
        Write-Output "NULLIMAGE"
        exit 2
    }
    $img.Save($Out, [System.Drawing.Imaging.ImageFormat]::Png)
    $img.Dispose()
    Write-Output "OK"
    exit 0
} catch {
    Write-Output ("ERR " + $_.Exception.GetType().Name + ": " + $_.Exception.Message)
    exit 1
}
