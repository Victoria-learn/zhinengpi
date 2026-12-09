param([Parameter(Mandatory)][string]$SourceFile, [string]$PageList)
$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = [Text.UTF8Encoding]::new($false)
Add-Type -AssemblyName System.Runtime.WindowsRuntime
$null = [Windows.Storage.StorageFile,Windows.Storage,ContentType=WindowsRuntime]
$null = [Windows.Storage.Streams.IRandomAccessStream,Windows.Storage.Streams,ContentType=WindowsRuntime]
$null = [Windows.Graphics.Imaging.BitmapDecoder,Windows.Graphics.Imaging,ContentType=WindowsRuntime]
$null = [Windows.Graphics.Imaging.SoftwareBitmap,Windows.Graphics.Imaging,ContentType=WindowsRuntime]
$null = [Windows.Media.Ocr.OcrEngine,Windows.Foundation,ContentType=WindowsRuntime]
$null = [Windows.Media.Ocr.OcrResult,Windows.Foundation,ContentType=WindowsRuntime]
$overloads = [System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object { $_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 }
$generic = $overloads | Where-Object { $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1' }
$plain = $overloads | Where-Object { $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncAction' }

function Wait-Result($operation, [Type]$resultType) {
    $task = $generic.MakeGenericMethod($resultType).Invoke($null, @($operation))
    $task.Wait()
    return $task.Result
}

function Read-Page($stream, $engine) {
    $decoder = Wait-Result ([Windows.Graphics.Imaging.BitmapDecoder]::CreateAsync($stream)) ([Windows.Graphics.Imaging.BitmapDecoder])
    $transform = [Windows.Graphics.Imaging.BitmapTransform,Windows.Graphics.Imaging,ContentType=WindowsRuntime]::new()
    $maximum = [Windows.Media.Ocr.OcrEngine]::MaxImageDimension
    $scale = [Math]::Min(1.0, $maximum / [Math]::Max($decoder.PixelWidth, $decoder.PixelHeight))
    $transform.ScaledWidth = [uint32][Math]::Max(1, [Math]::Floor($decoder.PixelWidth * $scale))
    $transform.ScaledHeight = [uint32][Math]::Max(1, [Math]::Floor($decoder.PixelHeight * $scale))
    $pixels = Wait-Result ($decoder.GetSoftwareBitmapAsync([Windows.Graphics.Imaging.BitmapPixelFormat]::Bgra8, [Windows.Graphics.Imaging.BitmapAlphaMode]::Premultiplied, $transform, [Windows.Graphics.Imaging.ExifOrientationMode]::RespectExifOrientation, [Windows.Graphics.Imaging.ColorManagementMode]::DoNotColorManage)) ([Windows.Graphics.Imaging.SoftwareBitmap])
    try {
        $recognized = Wait-Result ($engine.RecognizeAsync($pixels)) ([Windows.Media.Ocr.OcrResult])
        return ($recognized.Lines | ForEach-Object Text) -join "`n"
    } finally { $pixels.Dispose() }
}

try {
    $language = [Windows.Media.Ocr.OcrEngine]::AvailableRecognizerLanguages | Where-Object LanguageTag -like 'zh-*' | Select-Object -First 1
    if ($language) { $engine = [Windows.Media.Ocr.OcrEngine]::TryCreateFromLanguage($language) }
    else { $engine = [Windows.Media.Ocr.OcrEngine]::TryCreateFromUserProfileLanguages() }
    if (-not $engine) { throw 'OCR_LANGUAGE' }
    $source = Wait-Result ([Windows.Storage.StorageFile]::GetFileFromPathAsync($SourceFile)) ([Windows.Storage.StorageFile])
    $output = [System.Collections.Generic.List[string]]::new()
    if ($PageList) {
        $null = [Windows.Data.Pdf.PdfDocument,Windows.Data.Pdf,ContentType=WindowsRuntime]
        $pdf = Wait-Result ([Windows.Data.Pdf.PdfDocument]::LoadFromFileAsync($source)) ([Windows.Data.Pdf.PdfDocument])
        foreach ($index in $PageList.Split(',')) {
            $page = $pdf.GetPage([uint32]$index)
            $stream = [Windows.Storage.Streams.InMemoryRandomAccessStream,Windows.Storage.Streams,ContentType=WindowsRuntime]::new()
            try {
                $render = [Windows.Data.Pdf.PdfPageRenderOptions,Windows.Data.Pdf,ContentType=WindowsRuntime]::new()
                $factor = [Math]::Min(2.0, 3600.0 / [Math]::Max($page.Size.Width, $page.Size.Height))
                $render.DestinationWidth = [uint32][Math]::Max(1, [Math]::Round($page.Size.Width * $factor))
                $action = $page.RenderToStreamAsync($stream, $render)
                $plain.Invoke($null, @($action)).Wait()
                $stream.Seek(0)
                $output.Add((Read-Page $stream $engine))
            } finally { $stream.Dispose(); $page.Dispose() }
        }
    } else {
        $stream = Wait-Result ($source.OpenAsync([Windows.Storage.FileAccessMode]::Read)) ([Windows.Storage.Streams.IRandomAccessStream])
        try { $output.Add((Read-Page $stream $engine)) } finally { $stream.Dispose() }
    }
    [Console]::Write((ConvertTo-Json -InputObject $output.ToArray() -Compress))
} catch {
    [Console]::Error.WriteLine($_.Exception.GetBaseException().Message)
    [Console]::Error.WriteLine($_.ScriptStackTrace)
    exit 1
}
