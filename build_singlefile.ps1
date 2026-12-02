[CmdletBinding()]
param(
    [string]$Python = '',
    [ValidatePattern('^[A-Za-z0-9][A-Za-z0-9.+_-]{0,63}$')]
    [string]$Version = '0.2.0',
    [switch]$InstallDependencies,
    [switch]$SkipTests
)
$ErrorActionPreference = 'Stop'
Set-StrictMode -Version Latest
$repoRoot = [IO.Path]::GetFullPath($PSScriptRoot)
if (-not $Python) { $Python = Join-Path $repoRoot '.venv-build\Scripts\python.exe' }
if (-not (Test-Path -LiteralPath $Python -PathType Leaf)) { throw 'Crea .venv-build con Python 3.12 x64 o indica -Python.' }

function Get-SafeSinglefilePath([string]$Relative) {
    $target = [IO.Path]::GetFullPath((Join-Path $repoRoot $Relative))
    $prefix = $repoRoot.TrimEnd('\', '/') + [IO.Path]::DirectorySeparatorChar
    if (-not $target.StartsWith($prefix, [StringComparison]::OrdinalIgnoreCase)) { throw "Salida fuera del proyecto: $target" }
    $cursor = $target
    while ($cursor.Length -gt $repoRoot.Length) {
        if (Test-Path -LiteralPath $cursor) {
            if ((Get-Item -LiteralPath $cursor -Force).Attributes -band [IO.FileAttributes]::ReparsePoint) {
                throw "No se escribe a través de un enlace o unión: $cursor"
            }
        }
        $cursor = [IO.Path]::GetDirectoryName($cursor)
    }
    return $target
}

function Invoke-BuildPython([string[]]$Arguments) {
    & $Python @Arguments
    if ($LASTEXITCODE -ne 0) { throw "Python terminó con código $LASTEXITCODE." }
}

function Test-SinglefileCopy([string]$Executable, [string]$ReportPath, [string]$ExpectedHash,
                             [string]$PrivateLog, $Inspection) {
    $validation = [ordered]@{
        status='failed'; success=$false; attempted=$false; started=$false;
        copied_exe_sha256=$null; only_executable_copied=$false; working_directory_is_temp=$false;
        child_python_environment_removed=$false; child_path_windows_only=$false;
        exit_code=$null; native_error_code=$null; error_type=$null;
        reason=$null; self_test=$null; static_inspection=$Inspection;
        checked_utc=[DateTime]::UtcNow.ToString('o')
    }
    try {
        if ($Inspection.available -and $Inspection.success -ne $true) {
            throw 'La inspección estática no aprobó el ejecutable.'
        }
        # Se conserva este temporal para inspección. No hay borrado recursivo.
        $tempBase = [IO.Path]::GetFullPath([IO.Path]::GetTempPath())
        $tempDirectory = [IO.Path]::GetFullPath((Join-Path $tempBase ('FortniteChestTracker-onefile-' + [Guid]::NewGuid().ToString('N'))))
        $tempPrefix = $tempBase.TrimEnd('\', '/') + [IO.Path]::DirectorySeparatorChar
        if (-not $tempDirectory.StartsWith($tempPrefix, [StringComparison]::OrdinalIgnoreCase) -or $tempDirectory -eq $tempBase) {
            throw 'Carpeta de comprobación fuera del temporal esperado.'
        }
        ('temporary_directory=' + $tempDirectory) | Set-Content -LiteralPath $PrivateLog -Encoding UTF8
        New-Item -ItemType Directory -Path $tempDirectory | Out-Null
        $tempExe = Join-Path $tempDirectory 'FortniteChestTracker.exe'
        $tempReport = Join-Path $tempDirectory 'self-test.json'
        Copy-Item -LiteralPath $Executable -Destination $tempExe
        $validation.only_executable_copied = $true
        $copiedHash = (Get-FileHash -LiteralPath $tempExe -Algorithm SHA256).Hash.ToLowerInvariant()
        $validation.copied_exe_sha256 = $copiedHash
        if ($copiedHash -ne $ExpectedHash) { throw 'La copia de prueba no coincide con el SHA256 de la distribución.' }
        $windowsRoot = [Environment]::GetFolderPath([Environment+SpecialFolder]::Windows)
        if (-not $windowsRoot) { throw 'No se pudo identificar la carpeta de Windows.' }
        $start = New-Object System.Diagnostics.ProcessStartInfo
        $start.FileName = $tempExe
        $start.Arguments = '--self-test-json "' + $tempReport + '"'
        $start.WorkingDirectory = $tempDirectory
        $start.UseShellExecute = $false
        $start.CreateNoWindow = $true
        $start.WindowStyle = [Diagnostics.ProcessWindowStyle]::Hidden
        # Solo se modifica el entorno del hijo. El entorno del desarrollador permanece intacto.
        foreach ($name in @('PYTHONHOME', 'PYTHONPATH', 'VIRTUAL_ENV', 'CONDA_PREFIX', 'FCT_BUNDLE_RESOURCES')) {
            $start.EnvironmentVariables.Remove($name)
        }
        $start.EnvironmentVariables['PATH'] = ((Join-Path $windowsRoot 'System32'), $windowsRoot, (Join-Path $windowsRoot 'System32\Wbem')) -join ';'
        $validation.working_directory_is_temp = $true
        $validation.child_python_environment_removed = $true
        $validation.child_path_windows_only = $true
        $process = New-Object System.Diagnostics.Process
        $process.StartInfo = $start
        $validation.attempted = $true
        if (-not $process.Start()) { throw 'Windows no inició el ejecutable.' }
        $validation.started = $true
        if (-not $process.WaitForExit(180000)) {
            try {
                # .NET moderno: detener también el hijo del bootloader onefile.
                $process.Kill($true)
            } catch {
                # Windows PowerShell clásico no ofrece Kill(entireProcessTree).
                # El PID es exclusivamente el proceso que acabamos de iniciar.
                & (Join-Path $windowsRoot 'System32\taskkill.exe') /PID $process.Id /T /F *> $null
            }
            $process.WaitForExit(10000) | Out-Null
            $validation.reason = 'El diagnóstico agotó el límite de 180 segundos.'
        } else {
            $process.Refresh()
            $validation.exit_code = $process.ExitCode
            if (Test-Path -LiteralPath $tempReport -PathType Leaf) {
                $smoke = Get-Content -LiteralPath $tempReport -Raw | ConvertFrom-Json
                # No publicar rutas, mensajes de bibliotecas ni valores del entorno.
                $publicSmoke = [ordered]@{}
                foreach ($key in @('success', 'frozen', 'model_loaded', 'vault_in_grammar', 'art_frames',
                                    'ui_loaded', 'overlay_loaded', 'overlay_undo', 'report_loaded',
                                    'bundled_documentation', 'audio_backend_loaded', 'workbook_roundtrip', 'audio_recorded')) {
                    if ($key -in $smoke.PSObject.Properties.Name) {
                        $value = $smoke.$key
                        if ($value -is [bool] -or $value -is [int] -or $value -is [long]) { $publicSmoke[$key] = $value }
                    }
                }
                $validation.self_test = $publicSmoke
                if ($process.ExitCode -eq 0 -and $smoke.success -eq $true -and
                    $smoke.frozen -eq $true -and $smoke.audio_recorded -eq $false) {
                    $validation.status = 'passed'
                    $validation.success = $true
                } else { $validation.reason = 'El diagnóstico del ejecutable no aprobó todos los componentes.' }
                Get-Content -LiteralPath $tempReport -Raw | Add-Content -LiteralPath $PrivateLog -Encoding UTF8
            } else { $validation.reason = 'El proceso terminó sin producir un informe de diagnóstico.' }
        }
        $process.Dispose()
    } catch {
        $baseException = $_.Exception.GetBaseException()
        $validation.error_type = $baseException.GetType().FullName
        $validation.reason = 'No se pudo completar la comprobación aislada del ejecutable.'
        try { $_ | Out-String | Add-Content -LiteralPath $PrivateLog -Encoding UTF8 } catch { }
        if ($baseException -is [ComponentModel.Win32Exception]) {
            $validation.native_error_code = $baseException.NativeErrorCode
            if ($baseException.NativeErrorCode -in @(5, 225, 226, 577, 1260, 4551) -or
                $baseException.Message -match '(?i)application.control|blocked|bloquead|directiva|policy') {
                $validation.status = 'blocked'
                $validation.reason = 'Windows no permitió iniciar el ejecutable. Se conserva sin validar su ejecución.'
            }
        }
    }
    $validation | ConvertTo-Json -Depth 12 | Set-Content -LiteralPath $ReportPath -Encoding UTF8
    return $validation
}

Push-Location -LiteralPath $repoRoot
try {
    Invoke-BuildPython -Arguments @('-B', '-c', 'import struct,sys; assert sys.platform==''win32'' and struct.calcsize(''P'')==8 and sys.version_info[:2]==(3,12), ''Se requiere Python 3.12 de Windows x64''')
    if ($InstallDependencies) { Invoke-BuildPython -Arguments @('-m', 'pip', 'install', '-r', 'requirements-build.txt') }
    Invoke-BuildPython -Arguments @('-m', 'pip', 'check')
    foreach ($required in @('voice_counter.py', 'app_paths.py', 'bundle_smoke.py', 'GUIA_USO.md',
                             'docs\LICENCIAS.md', 'scripts\collect_licenses.py', 'packaging_config.py', 'FortniteChestTracker-onefile.spec')) {
        if (-not (Test-Path -LiteralPath (Join-Path $repoRoot $required) -PathType Leaf)) { throw "Falta $required." }
    }
    $modelRoot = Join-Path $repoRoot 'voice_models\vosk-model-small-es-0.42'
    foreach ($file in @('README', 'am\final.mdl', 'conf\mfcc.conf', 'conf\model.conf',
                       'graph\Gr.fst', 'graph\HCLr.fst', 'graph\disambig_tid.int', 'graph\phones\word_boundary.int',
                       'ivector\final.dubm', 'ivector\final.ie', 'ivector\final.mat',
                       'ivector\global_cmvn.stats', 'ivector\online_cmvn.conf', 'ivector\splice.conf')) {
        if (-not (Test-Path -LiteralPath (Join-Path $modelRoot $file) -PathType Leaf)) { throw "Modelo incompleto: falta $file." }
    }
    if ($SkipTests) { Write-Warning 'Pruebas omitidas de forma explícita; se registrará en BUILD_INFO.json.' }
    else {
        Invoke-BuildPython -Arguments @('-B', '-m', 'unittest', 'discover', '-s', '.', '-p', 'test_voice*.py')
        Invoke-BuildPython -Arguments @('-B', '-m', 'unittest', 'discover', '-s', '.', '-p', 'test_app_paths*.py')
        Invoke-BuildPython -Arguments @('-B', '-m', 'unittest', 'discover', '-s', '.', '-p', 'test_bundle*.py')
    }
    $buildId = $Version + '-' + (Get-Date -Format 'yyyyMMdd-HHmmss') + '-' + [Guid]::NewGuid().ToString('N').Substring(0, 6)
    $workPath = Get-SafeSinglefilePath ('build\singlefile\' + $buildId)
    $resourcesPath = Get-SafeSinglefilePath ('build\singlefile\' + $buildId + '\bundle-resources')
    $distPath = Get-SafeSinglefilePath ('dist\singlefile\' + $buildId)
    $releasePath = Get-SafeSinglefilePath 'dist\releases'
    $releaseExe = Get-SafeSinglefilePath ('dist\releases\FortniteChestTracker-' + $Version + '-windows-x64.exe')
    foreach ($target in @($releaseExe, ($releaseExe + '.sha256'), ($releaseExe + '.validation.json'))) {
        if (Test-Path -LiteralPath $target) { throw 'Ya existe una salida de esa versión. Usa una versión nueva; no se sobrescribe.' }
    }
    New-Item -ItemType Directory -Path $workPath, $resourcesPath, $distPath, $releasePath -Force | Out-Null
    Copy-Item -LiteralPath (Join-Path $repoRoot 'GUIA_USO.md') -Destination $resourcesPath
    Copy-Item -LiteralPath (Join-Path $repoRoot 'docs\LICENCIAS.md') -Destination $resourcesPath
    Invoke-BuildPython -Arguments @('-B', 'scripts\collect_licenses.py', '--output', $resourcesPath)
    $commit = 'sin-git'
    $dirty = $null
    if (Get-Command git -ErrorAction SilentlyContinue) {
        try {
            $candidate = & git -C $repoRoot rev-parse HEAD 2>$null
            if ($LASTEXITCODE -eq 0) {
                $commit = "$candidate".Trim()
                $dirty = [bool](& git -C $repoRoot status --porcelain 2>$null)
            }
        } catch { }
    }
    [ordered]@{ version=$Version; commit=$commit; source_dirty=$dirty; platform='windows-x64'; distribution='singlefile';
        built_utc=[DateTime]::UtcNow.ToString('o'); tests_run=(-not [bool]$SkipTests);
        model='vosk-model-small-es-0.42'; signed=$false; executable_test_status='pending_external_validation';
        validation_report=[IO.Path]::GetFileName($releaseExe + '.validation.json') } |
        ConvertTo-Json | Set-Content -LiteralPath (Join-Path $resourcesPath 'BUILD_INFO.json') -Encoding UTF8
    $manifest = @(Get-ChildItem -LiteralPath $resourcesPath -File -Recurse | Sort-Object FullName | ForEach-Object {
        [ordered]@{ path=$_.FullName.Substring($resourcesPath.Length + 1).Replace('\','/'); bytes=$_.Length;
            sha256=(Get-FileHash -LiteralPath $_.FullName -Algorithm SHA256).Hash.ToLowerInvariant() }
    })
    $manifest | ConvertTo-Json -Depth 4 | Set-Content -LiteralPath (Join-Path $resourcesPath 'RESOURCE_MANIFEST.json') -Encoding UTF8
    $previousResources = [Environment]::GetEnvironmentVariable('FCT_BUNDLE_RESOURCES', 'Process')
    try {
        $env:FCT_BUNDLE_RESOURCES = $resourcesPath
        Invoke-BuildPython -Arguments @('-B', '-m', 'PyInstaller', '--clean', '--noconfirm', '--workpath', $workPath,
                                       '--distpath', $distPath, (Join-Path $repoRoot 'FortniteChestTracker-onefile.spec'))
    } finally { [Environment]::SetEnvironmentVariable('FCT_BUNDLE_RESOURCES', $previousResources, 'Process') }
    $builtExe = Join-Path $distPath 'FortniteChestTracker.exe'
    if (-not (Test-Path -LiteralPath $builtExe -PathType Leaf)) { throw 'No se generó el ejecutable de un solo archivo.' }
    [IO.File]::Copy($builtExe, $releaseExe, $false)
    $hash = (Get-FileHash -LiteralPath $releaseExe -Algorithm SHA256).Hash.ToLowerInvariant()
    ($hash + '  ' + [IO.Path]::GetFileName($releaseExe)) | Set-Content -LiteralPath ($releaseExe + '.sha256') -Encoding ascii
    # El EXE y su hash se conservan antes de cualquier intento de ejecución.
    $inspection = [ordered]@{ available=$false; success=$null; summary=$null }
    $inspector = Join-Path $repoRoot 'scripts\inspect_executable.py'
    if (Test-Path -LiteralPath $inspector -PathType Leaf) {
        $inspection.available = $true
        $inspectionPath = Join-Path $workPath 'static-inspection.json'
        try {
            & $Python -B $inspector --exe $releaseExe --report $inspectionPath *> (Join-Path $workPath 'inspection-private.log')
            $inspectionExitCode = $LASTEXITCODE
            if (Test-Path -LiteralPath $inspectionPath -PathType Leaf) {
                $inspected = Get-Content -LiteralPath $inspectionPath -Raw | ConvertFrom-Json
                $inspection.success = $inspectionExitCode -eq 0 -and $inspected.success -eq $true
                if ('summary' -in $inspected.PSObject.Properties.Name) { $inspection.summary = $inspected.summary }
            } else { $inspection.success = $false }
        } catch {
            $inspection.success = $false
            $_ | Out-String | Add-Content -LiteralPath (Join-Path $workPath 'inspection-private.log') -Encoding UTF8
        }
    }
    $validation = Test-SinglefileCopy -Executable $releaseExe -ReportPath ($releaseExe + '.validation.json') `
        -ExpectedHash $hash -PrivateLog (Join-Path $workPath 'validation-private.log') -Inspection $inspection
    Write-Host ('EXE: {0} ({1:N1} MiB)' -f $releaseExe, ((Get-Item -LiteralPath $releaseExe).Length / 1MB))
    Write-Host "SHA256: $hash"
    if ($validation.status -eq 'passed') { Write-Host 'Validación aislada: passed.' }
    else { Write-Warning ('Validación aislada: ' + $validation.status + '. Se conservan EXE y SHA256. ' + $validation.reason) }
} finally { Pop-Location }
