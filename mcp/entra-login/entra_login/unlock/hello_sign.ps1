<#
  Windows Hello / TPM key operations via WinRT KeyCredentialManager.

  -CheckOnly                          : print SUPPORTED=True/False (no prompt)
  -KeyName <name> -Create             : create the TPM-backed key if missing; reports
                                        CREATED and ATTESTATION (TPM vs software fallback)
  -KeyName <name> -ChallengeB64 <b64> : sign the challenge (triggers fingerprint/PIN)

  Output is KEY=VALUE lines: SUPPORTED=, CREATED=, ATTESTATION=, SIGNATURE=, WARN=, ERROR=.
  The TPM-resident private key never leaves the TPM; only a signature is emitted.

  Buffer marshaling note (PowerShell 5.1): byte[] -> IBuffer uses AsBuffer (a real .NET
  buffer that binds to the WinRT call); IBuffer -> byte[] uses reflection Invoke of
  WindowsRuntimeBufferExtensions.ToArray, because PowerShell's ::ToArray() overload
  resolution can't bind the __ComObject the WinRT call returns.
#>
[CmdletBinding()]
param(
    [string]$KeyName = "entra-login-hello",
    [string]$ChallengeB64,
    [switch]$Create,
    [switch]$CheckOnly
)

$ErrorActionPreference = "Stop"
$fgLifted = $false
try {
    Add-Type -AssemblyName System.Runtime.WindowsRuntime | Out-Null
    $asTaskGeneric = ([System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object {
            $_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and
            $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1' })[0]
    function Await($op, $resultType) {
        $m = $asTaskGeneric.MakeGenericMethod($resultType)
        $t = $m.Invoke($null, @($op)); $t.Wait(); $t.Result
    }

    [void][Windows.Security.Credentials.KeyCredentialManager, Windows.Security.Credentials, ContentType = WindowsRuntime]
    [void][Windows.Security.Credentials.KeyCredentialCreationOption, Windows.Security.Credentials, ContentType = WindowsRuntime]
    [void][Windows.Security.Credentials.KeyCredentialStatus, Windows.Security.Credentials, ContentType = WindowsRuntime]
    [void][Windows.Security.Credentials.KeyCredentialRetrievalResult, Windows.Security.Credentials, ContentType = WindowsRuntime]
    [void][Windows.Security.Credentials.KeyCredentialOperationResult, Windows.Security.Credentials, ContentType = WindowsRuntime]
    [void][Windows.Security.Credentials.KeyCredentialAttestationResult, Windows.Security.Credentials, ContentType = WindowsRuntime]

    # P/Invoke helper to lift Windows' foreground lock, so the Hello consent dialog
    # (raised by a background broker from this non-foreground subprocess) is allowed to
    # come to the front instead of only flashing in the taskbar.
    Add-Type @"
using System;
using System.Runtime.InteropServices;
public static class Fg {
    [DllImport("user32.dll", SetLastError=true)]
    [return: MarshalAs(UnmanagedType.Bool)]
    public static extern bool AllowSetForegroundWindow(int dwProcessId);
    [DllImport("user32.dll", SetLastError=true)]
    [return: MarshalAs(UnmanagedType.Bool)]
    public static extern bool SystemParametersInfo(uint a, uint b, ref uint c, uint d);
    [DllImport("user32.dll", SetLastError=true, EntryPoint="SystemParametersInfoW")]
    [return: MarshalAs(UnmanagedType.Bool)]
    public static extern bool SystemParametersInfoSet(uint a, uint b, UIntPtr c, uint d);
    const int ASFW_ANY = -1;
    const uint GET = 0x2000, SET = 0x2001, SENDCHANGE = 0x0002;
    public static uint GetTimeout(){ uint v = 0; SystemParametersInfo(GET, 0, ref v, 0); return v; }
    public static void SetTimeout(uint ms){ SystemParametersInfoSet(SET, 0, (UIntPtr)ms, SENDCHANGE); }
    public static void Allow(){ AllowSetForegroundWindow(ASFW_ANY); }
}
"@

    if ($CheckOnly) {
        $sup = Await ([Windows.Security.Credentials.KeyCredentialManager]::IsSupportedAsync()) ([bool])
        Write-Output ("SUPPORTED=" + $sup)
        return
    }

    # Both create and sign raise the Hello consent UI — lift the foreground lock now,
    # restored in the finally block.
    $fgPrev = [Fg]::GetTimeout()
    [Fg]::SetTimeout(0)
    [Fg]::Allow()
    $fgLifted = $true

    $Success = [Windows.Security.Credentials.KeyCredentialStatus]::Success
    $NotFound = [Windows.Security.Credentials.KeyCredentialStatus]::NotFound

    # Open first. Only create when specifically NotFound, with FailIfExists, so a
    # transient open failure can never rotate/orphan an existing key.
    $res = Await ([Windows.Security.Credentials.KeyCredentialManager]::OpenAsync($KeyName)) ([Windows.Security.Credentials.KeyCredentialRetrievalResult])
    if ($res.Status -ne $Success) {
        if (-not $Create) { Write-Output ("ERROR=KeyNotFound:" + $res.Status); return }
        if ($res.Status -ne $NotFound) { Write-Output ("ERROR=OpenFailed:" + $res.Status); return }
        $opt = [Windows.Security.Credentials.KeyCredentialCreationOption]::FailIfExists
        $res = Await ([Windows.Security.Credentials.KeyCredentialManager]::RequestCreateAsync($KeyName, $opt)) ([Windows.Security.Credentials.KeyCredentialRetrievalResult])
        if ($res.Status -ne $Success) { Write-Output ("ERROR=CreateFailed:" + $res.Status); return }
        Write-Output "CREATED=ok"
        try {
            $att = Await ($res.Credential.GetAttestationAsync()) ([Windows.Security.Credentials.KeyCredentialAttestationResult])
            Write-Output ("ATTESTATION=" + $att.Status)
        }
        catch { Write-Output "ATTESTATION=unavailable" }
    }
    $cred = $res.Credential

    if ($ChallengeB64) {
        if (-not [Environment]::UserInteractive) { Write-Output "WARN=NonInteractiveSession" }
        $bytes = [Convert]::FromBase64String($ChallengeB64)
        $buf = [System.Runtime.InteropServices.WindowsRuntime.WindowsRuntimeBufferExtensions]::AsBuffer($bytes)
        $op = Await ($cred.RequestSignAsync($buf)) ([Windows.Security.Credentials.KeyCredentialOperationResult])
        if ($op.Status -ne $Success) { Write-Output ("ERROR=SignFailed:" + $op.Status); return }
        $toArray = [System.Runtime.InteropServices.WindowsRuntime.WindowsRuntimeBufferExtensions].GetMethods() |
            Where-Object { $_.Name -eq 'ToArray' -and $_.GetParameters().Count -eq 1 } | Select-Object -First 1
        $sigBytes = $toArray.Invoke($null, @([object]$op.Result))
        Write-Output ("SIGNATURE=" + [Convert]::ToBase64String($sigBytes))
    }
}
catch {
    Write-Output ("ERROR=Exception:" + $_.Exception.Message)
}
finally {
    if ($fgLifted) { [Fg]::SetTimeout($fgPrev) }
}
