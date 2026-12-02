[CmdletBinding()]
param(
    [string]$Python = '',
    [ValidatePattern('^[A-Za-z0-9][A-Za-z0-9.+_-]{0,63}$')]
    [string]$Version = '0.1.0-local',
    [switch]$InstallDependencies,
    [switch]$SkipTests,
    [switch]$SkipExecutableTest,
    [string]$ExecutableTestSkippedReason = ''
)
$ErrorActionPreference = 'Stop'
Set-StrictMode -Version Latest
$repoRoot = [IO.Path]::GetFullPath($PSScriptRoot)
if ($SkipExecutableTest -and [string]::IsNullOrWhiteSpace($ExecutableTestSkippedReason)) {
    throw '-SkipExecutableTest requiere -ExecutableTestSkippedReason con el motivo que se registrará en el paquete.'
}
if (-not $Python) { $Python = Join-Path $repoRoot '.venv-build\Scripts\python.exe' }
if (-not (Test-Path -LiteralPath $Python -PathType Leaf)) {
    throw 'No existe el Python de compilación. Crea .venv-build con Python 3.12 x64 o indica -Python.'
}

function Get-SafeBuildPath([string]$Relative) {
    $target = [IO.Path]::GetFullPath((Join-Path $repoRoot $Relative))
    $prefix = $repoRoot.TrimEnd('\', '/') + [IO.Path]::DirectorySeparatorChar
    if (-not $target.StartsWith($prefix, [StringComparison]::OrdinalIgnoreCase)) {
        throw "Ruta de salida fuera del proyecto: $target"
    }
    $cursor = $target
    while ($cursor.Length -gt $repoRoot.Length) {
        if (Test-Path -LiteralPath $cursor) {
            $item = Get-Item -LiteralPath $cursor -Force
            if ($item.Attributes -band [IO.FileAttributes]::ReparsePoint) {
                throw "No se escribe a través de un enlace o unión: $cursor"
            }
        }
        $cursor = [IO.Path]::GetDirectoryName($cursor)
    }
    return $target
}

function Invoke-Python([string[]]$Arguments) {
    & $Python @Arguments
    if ($LASTEXITCODE -ne 0) { throw "Python terminó con código $LASTEXITCODE." }
}

Push-Location -LiteralPath $repoRoot
try {
    Invoke-Python -Arguments @('-B', '-c', 'import struct,sys; assert sys.platform==''win32'' and struct.calcsize(''P'')==8 and sys.version_info[:2]==(3,12), ''Se requiere Python 3.12 de Windows x64''')
    if ($InstallDependencies) {
        Invoke-Python -Arguments @('-m', 'pip', 'install', '-r', (Join-Path $repoRoot 'requirements-build.txt'))
    }
    Invoke-Python -Arguments @('-m', 'pip', 'check')
    foreach ($required in @('voice_counter.py', 'app_paths.py', 'GUIA_USO.md', 'FortniteChestTracker.spec', 'scripts\collect_licenses.py')) {
        if (-not (Test-Path -LiteralPath (Join-Path $repoRoot $required) -PathType Leaf)) { throw "Falta $required." }
    }
    $modelRoot = Join-Path $repoRoot 'voice_models\vosk-model-small-es-0.42'
    foreach ($file in @('README', 'am\final.mdl', 'conf\mfcc.conf', 'conf\model.conf',
                       'graph\Gr.fst', 'graph\HCLr.fst', 'graph\disambig_tid.int', 'graph\phones\word_boundary.int',
                       'ivector\final.dubm', 'ivector\final.ie', 'ivector\final.mat',
                       'ivector\global_cmvn.stats', 'ivector\online_cmvn.conf', 'ivector\splice.conf')) {
        if (-not (Test-Path -LiteralPath (Join-Path $modelRoot $file) -PathType Leaf)) { throw "Modelo incompleto: falta $file." }
    }
    if ($SkipTests) {
        Write-Warning 'Pruebas omitidas por petición explícita. Usa solo para reempaquetar la misma revisión ya probada.'
    } else {
        Invoke-Python -Arguments @('-B', '-m', 'unittest', 'discover', '-s', '.', '-p', 'test_voice*.py')
        Invoke-Python -Arguments @('-B', '-m', 'unittest', 'discover', '-s', '.', '-p', 'test_app_paths*.py')
        Invoke-Python -Arguments @('-B', '-m', 'unittest', 'discover', '-s', '.', '-p', 'test_bundle*.py')
    }
    # Cada ejecución usa carpetas nuevas; no borra ni reemplaza builds anteriores.
    $buildId = $Version + '-' + (Get-Date -Format 'yyyyMMdd-HHmmss') + '-' + [Guid]::NewGuid().ToString('N').Substring(0, 6)
    $workPath = Get-SafeBuildPath ('build\windows\' + $buildId)
    $distPath = Get-SafeBuildPath ('dist\windows\' + $buildId)
    $releasePath = Get-SafeBuildPath 'dist\releases'
    $zipPath = Get-SafeBuildPath ('dist\releases\FortniteChestTracker-' + $Version + '-windows-x64.zip')
    if ((Test-Path -LiteralPath $zipPath) -or (Test-Path -LiteralPath ($zipPath + '.sha256'))) {
        throw 'Ya existe un ZIP o su checksum para esa versión. Usa otra versión; no se sobrescribe.'
    }
    New-Item -ItemType Directory -Path $workPath, $distPath, $releasePath -Force | Out-Null
    Invoke-Python -Arguments @('-B', '-m', 'PyInstaller', '--clean', '--noconfirm', '--workpath', $workPath,
                               '--distpath', $distPath, (Join-Path $repoRoot 'FortniteChestTracker.spec'))
    $bundlePath = Join-Path $distPath 'FortniteChestTracker'
    if (-not (Test-Path -LiteralPath (Join-Path $bundlePath 'FortniteChestTracker.exe'))) { throw 'No se generó el ejecutable.' }
    # En onedir, resource_root() apunta a _internal. La ayuda congelada debe
    # encontrar guía y licencias antes de ejecutar su diagnóstico.
    $resourceRoot = Join-Path $bundlePath '_internal'
    if (-not (Test-Path -LiteralPath $resourceRoot -PathType Container)) { throw 'Falta la carpeta interna de recursos.' }
    Copy-Item -LiteralPath (Join-Path $repoRoot 'GUIA_USO.md') -Destination $resourceRoot
    Copy-Item -LiteralPath (Join-Path $repoRoot 'docs\LICENCIAS.md') -Destination $resourceRoot
    Invoke-Python -Arguments @('-B', (Join-Path $repoRoot 'scripts\collect_licenses.py'), '--output', $resourceRoot)
    if ($SkipExecutableTest) {
        Write-Warning ('El ejecutable se empaqueta SIN validación de ejecución: ' + $ExecutableTestSkippedReason)
    } else {
    # El diagnóstico no graba audio y queda fuera de la carpeta que se comprime.
    $selfTestPath = Join-Path $workPath 'frozen-self-test.json'
    $selfTest = Start-Process -FilePath (Join-Path $bundlePath 'FortniteChestTracker.exe') -ArgumentList @('--self-test-json', ('"' + $selfTestPath + '"')) -WindowStyle Hidden -PassThru
    if (-not $selfTest.WaitForExit(120000)) {
        $selfTest.Kill()
        throw 'El diagnóstico del ejecutable no terminó en 120 segundos.'
    }
    $selfTest.Refresh()
    if ($selfTest.ExitCode -ne 0 -or -not (Test-Path -LiteralPath $selfTestPath)) { throw 'Falló el diagnóstico del ejecutable empaquetado.' }
    $selfTestResult = Get-Content -LiteralPath $selfTestPath -Raw | ConvertFrom-Json
    if ($selfTestResult.success -ne $true) { throw 'El ejecutable no pudo validar Tk, imagen, Vosk, audio nativo o Excel.' }
    }
    Copy-Item -LiteralPath (Join-Path $repoRoot 'GUIA_USO.md') -Destination $bundlePath
    Copy-Item -LiteralPath (Join-Path $repoRoot 'docs\LICENCIAS.md') -Destination $bundlePath
    # Conservar también avisos legibles junto al EXE sin repetir las descargas.
    foreach ($notice in @('THIRD_PARTY_LICENSES.md', 'DEPENDENCIES.json')) {
        Copy-Item -LiteralPath (Join-Path $resourceRoot $notice) -Destination $bundlePath
    }
    Copy-Item -LiteralPath (Join-Path $resourceRoot 'LICENSES') -Destination $bundlePath -Recurse
    $forbidden = Get-ChildItem -LiteralPath $bundlePath -File -Recurse | Where-Object {
        $_.Extension -in @('.xlsx', '.sqlite', '.sqlite3', '.db', '.mp4', '.avi', '.pt', '.onnx') -or
        $_.FullName -match '[\\/](dataset|capturas|training_videos|torch|torchvision|ultralytics|cv2)[\\/]'
    }
    if ($forbidden) { throw ('El paquete contiene datos o módulos ajenos al contador: ' + $forbidden[0].Name) }
    $commit = 'sin-git'
    if (Get-Command git -ErrorAction SilentlyContinue) {
        $candidate = & git -C $repoRoot rev-parse HEAD 2>$null
        if ($LASTEXITCODE -eq 0) { $commit = "$candidate".Trim() }
    }
    [ordered]@{ version=$Version; commit=$commit; platform='windows-x64';
        built_utc=[DateTime]::UtcNow.ToString('o'); tests_run=(-not [bool]$SkipTests);
        model='vosk-model-small-es-0.42'; signed=$false;
        executable_test_run=(-not [bool]$SkipExecutableTest);
        executable_test_status=$(if ($SkipExecutableTest) { 'not_validated' } else { 'passed' });
        executable_test_skipped_reason=$(if ($SkipExecutableTest) { $ExecutableTestSkippedReason } else { $null }) } |
        ConvertTo-Json | Set-Content -LiteralPath (Join-Path $bundlePath 'BUILD_INFO.json') -Encoding UTF8
    $manifest = @(Get-ChildItem -LiteralPath $bundlePath -File -Recurse | Sort-Object FullName | ForEach-Object {
        [ordered]@{ path=$_.FullName.Substring($bundlePath.Length + 1).Replace('\','/');
            bytes=$_.Length; sha256=(Get-FileHash -LiteralPath $_.FullName -Algorithm SHA256).Hash.ToLowerInvariant() }
    })
    $manifest | ConvertTo-Json -Depth 4 | Set-Content -LiteralPath (Join-Path $bundlePath 'FILE_MANIFEST.json') -Encoding UTF8
    # ZipFile incluye también archivos ocultos; Compress-Archive puede omitirlos.
    Add-Type -AssemblyName System.IO.Compression.FileSystem
    [IO.Compression.ZipFile]::CreateFromDirectory($distPath, $zipPath, [IO.Compression.CompressionLevel]::Optimal, $false)
    $hash = (Get-FileHash -LiteralPath $zipPath -Algorithm SHA256).Hash.ToLowerInvariant()
    ($hash + '  ' + [IO.Path]::GetFileName($zipPath)) | Set-Content -LiteralPath ($zipPath + '.sha256') -Encoding ascii
    $folderBytes = (Get-ChildItem -LiteralPath $bundlePath -File -Recurse | Measure-Object Length -Sum).Sum
    Write-Host ('Carpeta: {0:N1} MiB; ZIP: {1:N1} MiB' -f ($folderBytes / 1MB), ((Get-Item -LiteralPath $zipPath).Length / 1MB))
    Write-Host "ZIP: $zipPath"
    Write-Host "SHA256: $hash"
} finally {
    Pop-Location
}
