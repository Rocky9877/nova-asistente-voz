param(
    [Parameter(Mandatory = $true)]
    [string]$Destino
)

$ErrorActionPreference = 'Stop'
$pythonNova = Join-Path $PSScriptRoot '.venv/Scripts/python.exe'
$entradaNova = Join-Path $PSScriptRoot 'escritorio.pyw'
$iconoNova = Join-Path $PSScriptRoot 'nova.ico'
$trabajoNova = Join-Path ([System.IO.Path]::GetTempPath()) "nova-build-$([guid]::NewGuid().ToString('N'))"

if (!(Test-Path -LiteralPath $pythonNova)) {
    throw 'Falta el entorno Python de Nova en nova/.venv.'
}
if (Test-Path -LiteralPath (Join-Path $Destino 'Nova')) {
    throw 'El destino ya contiene una carpeta Nova. Elija una carpeta de salida nueva.'
}
New-Item -ItemType Directory -Path $trabajoNova | Out-Null
$argumentosNova = @(
    '--noconfirm', '--onedir', '--windowed', '--name', 'Nova',
    '--distpath', $Destino, '--workpath', (Join-Path $trabajoNova 'work'),
    '--specpath', $trabajoNova,
    '--icon', $iconoNova, '--add-data', "$iconoNova;.",
    '--collect-data', 'faster_whisper',
    '--collect-binaries', 'ctranslate2',
    '--collect-binaries', '_sounddevice_data',
    '--exclude-module', 'torch',
    '--exclude-module', 'tensorflow',
    '--exclude-module', 'transformers',
    '--copy-metadata', 'faster-whisper',
    '--copy-metadata', 'ctranslate2',
    '--copy-metadata', 'sounddevice',
    '--copy-metadata', 'onnxruntime',
    '--copy-metadata', 'av',
    '--copy-metadata', 'numpy',
    $entradaNova
)
& $pythonNova -m PyInstaller @argumentosNova
if ($LASTEXITCODE -ne 0) {
    throw "No se pudo compilar Nova. Archivos de compilación en $trabajoNova."
}

$guiaNova = @'
Nova Escritorio · Vista previa para Windows

1. Extraiga toda la carpeta Nova y abra Nova.exe.
2. Para chat local, abra Ollama e instale el modelo con: ollama pull qwen3.5:4b
   También puede añadir y probar su propia clave de NVIDIA en Ajustes.
3. Para dictar, coloque los archivos del modelo de voz en
   %LOCALAPPDATA%\Nova\modelos\faster-whisper-base
   Modelo: https://huggingface.co/Systran/faster-whisper-base/tree/main
   Descargue config.json, model.bin, tokenizer.json y vocabulary.txt.
   Pulse Dictar, hable, termine el dictado y revise el texto antes de enviarlo.

El historial se guarda en %LOCALAPPDATA%\Nova\escritorio.sqlite3.
Windows guarda la clave de NVIDIA en su Administrador de credenciales.
La conexión a NVIDIA se activa desde Ajustes. Se necesita internet para NVIDIA.
'@
$guiaNova | Set-Content -LiteralPath (Join-Path $Destino 'Nova/LEEME.txt') -Encoding UTF8
Write-Output "Aplicación compilada en $(Join-Path $Destino 'Nova')."
