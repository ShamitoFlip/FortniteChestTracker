# OCR local de Windows. Solo recibe imágenes externas; no accede al juego.
$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = [System.Text.UTF8Encoding]::new($false)
Add-Type -AssemblyName System.Runtime.WindowsRuntime
$null = [Windows.Storage.StorageFile, Windows.Storage, ContentType=WindowsRuntime]
$null = [Windows.Storage.Streams.InMemoryRandomAccessStream, Windows.Storage.Streams, ContentType=WindowsRuntime]
$null = [Windows.Storage.Streams.DataWriter, Windows.Storage.Streams, ContentType=WindowsRuntime]
$null = [Windows.Graphics.Imaging.BitmapDecoder, Windows.Foundation, ContentType=WindowsRuntime]
$null = [Windows.Media.Ocr.OcrEngine, Windows.Foundation, ContentType=WindowsRuntime]
$asTask = [System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object {
    $_.Name -eq 'AsTask' -and $_.IsGenericMethod -and $_.GetParameters().Count -eq 1 -and
    $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1'
} | Select-Object -First 1
function Await($operation, $type) {
    $task = $asTask.MakeGenericMethod($type).Invoke($null, @($operation))
    $task.GetAwaiter().GetResult()
}
function ReadRegion($png) {
    $stream = $null
    $bitmap = $null
    try {
        $stream = [Windows.Storage.Streams.InMemoryRandomAccessStream]::new()
        $dataWriter = [Windows.Storage.Streams.DataWriter]::new($stream)
        try {
            $dataWriter.WriteBytes([Convert]::FromBase64String($png))
            $null = Await ($dataWriter.StoreAsync()) ([uint32])
            $null = $dataWriter.DetachStream()
        } finally { $dataWriter.Dispose() }
        $stream.Seek(0)
        $decoder = Await ([Windows.Graphics.Imaging.BitmapDecoder]::CreateAsync($stream)) ([Windows.Graphics.Imaging.BitmapDecoder])
        $bitmap = Await ($decoder.GetSoftwareBitmapAsync()) ([Windows.Graphics.Imaging.SoftwareBitmap])
        $result = Await ($engine.RecognizeAsync($bitmap)) ([Windows.Media.Ocr.OcrResult])
        foreach ($ocrLine in $result.Lines) {
            $rects = @($ocrLine.Words | ForEach-Object { $_.BoundingRect })
            if ($rects.Count -eq 0) { continue }
            $left = ($rects | Measure-Object X -Minimum).Minimum
            $top = ($rects | Measure-Object Y -Minimum).Minimum
            $right = ($rects | ForEach-Object { $_.X + $_.Width } | Measure-Object -Maximum).Maximum
            $bottom = ($rects | ForEach-Object { $_.Y + $_.Height } | Measure-Object -Maximum).Maximum
            @{text=$ocrLine.Text; box=@(($left / $bitmap.PixelWidth), ($top / $bitmap.PixelHeight),
                (($right - $left) / $bitmap.PixelWidth), (($bottom - $top) / $bitmap.PixelHeight))}
        }
    } finally {
        if ($null -ne $bitmap) { $bitmap.Dispose() }
        if ($null -ne $stream) { $stream.Dispose() }
    }
}
try {
    $engine = [Windows.Media.Ocr.OcrEngine]::TryCreateFromUserProfileLanguages()
    if ($null -eq $engine) { throw 'No hay un idioma OCR de Windows disponible.' }
    [Console]::WriteLine((@{ready=$true; language=$engine.RecognizerLanguage.LanguageTag} | ConvertTo-Json -Compress))
    while ($null -ne ($line = [Console]::ReadLine())) {
        try {
            $request = $line | ConvertFrom-Json
            $regions = @{}
            foreach ($property in $request.images.PSObject.Properties) {
                $regions[$property.Name] = @(ReadRegion $property.Value)
            }
            [Console]::WriteLine((@{regions=$regions} | ConvertTo-Json -Depth 8 -Compress))
        } catch {
            [Console]::WriteLine((@{error=$_.Exception.Message} | ConvertTo-Json -Compress))
        }
    }
} catch {
    [Console]::WriteLine((@{error=$_.Exception.Message} | ConvertTo-Json -Compress))
    exit 1
}
