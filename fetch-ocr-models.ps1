$ErrorActionPreference = "Stop"
$ProgressPreference = "SilentlyContinue"
Set-Location $PSScriptRoot

$release = "4.1.0"
$models = @{
    "ben" = "1cd0129288d1f74f6661c35e638e487bd146a66bb732ecd9e011e48dcb0df623"
    "eng" = "8280aed0782fe27257a68ea10fe7ef324ca0f8d85bd2fd145d1c2b560bcb66ba"
    "guj" = "8cbb1d139b63434b9e1154a3b51930a74ec1c9a6251b95d86d74d7f1cd706ed6"
    "hin" = "bd2e65a2184af08a167b0be2439e91fa5edbc4394399ca2f692b843ae26e78d6"
    "kan" = "6f195e0f33f0ec5118c97eff777ed70ac453d67c32bf06a43f79dab875f8ebfe"
    "mal" = "b4a8b1b2fd8c5754aa0f543568626aad514d94a6c1e138ef0bf1a329aa189ef0"
    "mar" = "799405456528ffd688bc8173ea9179c0646120436ac35099dccb175c4c70f652"
    "ori" = "90dfe91cea0b25cf96b2bb283905ba1452534776df3f00d47530939d56339534"
    "osd" = "9cf5d576fcc47564f11265841e5ca839001e7e6f38ff7f7aacf46d15a96b00ff"
    "pan" = "6971b1f5c4094da3d73cd13bc79429de912a31919330324556a26e3b4802b905"
    "tam" = "4b9ce85987f629dd31eaf87443a1646452a43cdf91fcf05e017382ad595dcb9e"
    "tel" = "81b0a1cfaf8bbf0f87da72b8c348264c6f24130766f5c4ade733fc20c05aaccc"
}
$target = Join-Path $PSScriptRoot "vendor\ocr\tessdata"
New-Item -ItemType Directory -Force $target | Out-Null

foreach ($name in $models.Keys) {
    $file = Join-Path $target "$name.traineddata"
    if ((Test-Path $file) -and (Get-FileHash $file -Algorithm SHA256).Hash.ToLower() -eq $models[$name]) { continue }
    Invoke-WebRequest "https://github.com/tesseract-ocr/tessdata_best/raw/$release/$name.traineddata" -OutFile $file
    if ((Get-FileHash $file -Algorithm SHA256).Hash.ToLower() -ne $models[$name]) {
        Remove-Item $file
        throw "Checksum mismatch for $name.traineddata"
    }
}
$rapid = @{
    "det/ch_PP-OCRv5_det_mobile" = "4d97c44a20d30a81aad087d6a396b08f786c4635742afc391f6621f5c6ae78ae"
    "rec/en_PP-OCRv5_rec_mobile" = "c3461add59bb4323ecba96a492ab75e06dda42467c9e3d0c18db5d1d21924be8"
}
$rapidTarget = Join-Path $PSScriptRoot "vendor\ocr\rapid"
New-Item -ItemType Directory -Force $rapidTarget | Out-Null

foreach ($name in $rapid.Keys) {
    $leaf = Split-Path $name -Leaf
    $file = Join-Path $rapidTarget "$leaf.onnx"
    if ((Test-Path $file) -and (Get-FileHash $file -Algorithm SHA256).Hash.ToLower() -eq $rapid[$name]) { continue }
    Invoke-WebRequest "https://www.modelscope.cn/models/RapidAI/RapidOCR/resolve/v3.10.0/onnx/PP-OCRv5/$name.onnx" -OutFile $file
    if ((Get-FileHash $file -Algorithm SHA256).Hash.ToLower() -ne $rapid[$name]) {
        Remove-Item $file
        throw "Checksum mismatch for $leaf.onnx"
    }
}
$layoutTarget = Join-Path $PSScriptRoot "vendor\ocr\layout"
New-Item -ItemType Directory -Force $layoutTarget | Out-Null
$layout = Join-Path $layoutTarget "layout_cdla.onnx"
$layoutHash = "25b1f27ec56aa932a48f30cbd6293c358a156280f4b20b0a973bab210c39f62c"
if (-not (Test-Path $layout) -or (Get-FileHash $layout -Algorithm SHA256).Hash.ToLower() -ne $layoutHash) {
    Invoke-WebRequest "https://www.modelscope.cn/models/RapidAI/RapidLayout/resolve/v1.2.0/onnx/pp_layout/layout_cdla.onnx" -OutFile $layout
    if ((Get-FileHash $layout -Algorithm SHA256).Hash.ToLower() -ne $layoutHash) {
        Remove-Item $layout
        throw "Checksum mismatch for layout_cdla.onnx"
    }
}
Write-Host "Text recognition models are ready in vendor\ocr."
