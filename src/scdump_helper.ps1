<#
  Star Citizen 解包助手（sc-dump.ps1）
  ─────────────────────────────────────
  把桌機上的遊戲資料解包（unp4k → unforge → ScDataDumper），只挑網站同步會用到的 JSON（含任務的合約）壓成 zip，
  上傳到 __SERVER_URL__ 當成「自己解包」的資料來源，上傳完網站會自動同步。

  第一次使用前（只要做一次）：
    1. 安裝 Docker Desktop（https://www.docker.com/products/docker-desktop/），裝好後打開它，等左下角顯示 Engine running。
    2. 下載 unp4k（https://github.com/dolkensp/unp4k/releases/tag/v5.0.5 的 unp4k-suite-win-x64），解壓縮到一個資料夾。
    3. 在網站後台「API 金鑰」建立一把金鑰，權限勾「scdump:write」，複製起來（腳本第一次執行會問）。
    4.（建議）安裝 Git（https://git-scm.com/download/win）；沒有 Git 也可以，腳本會改下載 zip。
    5. 在這個檔案上按右鍵 →「內容」→ 勾「解除封鎖」→ 確定。

  每次遊戲改版：
    1. 用 RSI Launcher 更新遊戲（LIVE），更新完關掉遊戲。
    2. 打開 PowerShell，切到這個檔案所在的資料夾，執行：
         powershell -ExecutionPolicy Bypass -File .\sc-dump.ps1
    3. 等它跑完（解包加輸出大約 20～60 分鐘，要 30 GB 左右的硬碟空間）。

  參數（都可以不加）：
    -Version 5.0.1   指定遊戲版本（讀不到遊戲的版本檔時用）
    -SkipExtract     不重新解包，沿用上次解出來的檔案（只重跑 ScDataDumper）
    -SkipDump        不解包也不重跑 ScDataDumper，直接把上次的輸出重新上傳
    -NoUpload        只做到壓縮檔，不上傳
    -NoSync          上傳後不要自動同步
    -KeepFiles       跑完保留解包出來的原始檔（預設刪掉，省硬碟空間）
    -Reset           重新設定（遊戲資料夾、unp4k 資料夾、工作資料夾、API 金鑰）
  設定存在同一個資料夾的 sc-dump.config.json（API 金鑰用 Windows 帳號加密，換電腦或換帳號要重新輸入）。
#>
param(
    [string]$Version = '',
    [switch]$SkipExtract,
    [switch]$SkipDump,
    [switch]$NoUpload,
    [switch]$NoSync,
    [switch]$KeepFiles,
    [switch]$Reset
)

$ErrorActionPreference = 'Stop'
$ServerUrl = '__SERVER_URL__'
# 網站同步會讀的檔案（相對於 ScDataDumper 的輸出資料夾）
$Files = @('__FILES__')
$DumperZip = 'https://github.com/octfx/ScDataDumper/archive/refs/heads/master.zip'
$DumperGit = 'https://github.com/octfx/ScDataDumper.git'

$Here = Split-Path -Parent $MyInvocation.MyCommand.Path
$ConfigPath = Join-Path $Here 'sc-dump.config.json'

function Step([string]$text) { Write-Host ''; Write-Host ('▶ ' + $text) -ForegroundColor Cyan }
function Info([string]$text) { Write-Host ('  ' + $text) }
function Warn([string]$text) { Write-Host ('  ⚠ ' + $text) -ForegroundColor Yellow }
function Fail([string]$text) { Write-Host ''; Write-Host ('✖ ' + $text) -ForegroundColor Red; exit 1 }
function Has-Command([string]$name) { return [bool](Get-Command $name -ErrorAction SilentlyContinue) }

# 執行外部程式但不顯示輸出，回傳結束代碼（Windows PowerShell 5.1 在 Stop 模式下把外部程式的 stderr 導向會直接中斷，這裡暫時改成 Continue）
function Invoke-Quiet([scriptblock]$block) {
    $ErrorActionPreference = 'Continue'
    & $block 2>&1 | Out-Null
    return $LASTEXITCODE
}

function Invoke-Native([string]$what, [scriptblock]$block) {
    & $block
    if ($LASTEXITCODE -ne 0) { Fail ('{0}失敗（結束代碼 {1}）' -f $what, $LASTEXITCODE) }
}

# ── 設定 ─────────────────────────────────────────────
$cfg = [ordered]@{ GameDir = ''; Unp4kDir = ''; WorkDir = ''; ApiKeyProtected = ''; LastUploaded = '' }
if ((Test-Path $ConfigPath) -and -not $Reset) {
    $saved = Get-Content $ConfigPath -Raw -Encoding UTF8 | ConvertFrom-Json
    foreach ($k in @($cfg.Keys)) { if ($saved.$k) { $cfg[$k] = [string]$saved.$k } }
}
function Save-Config { $cfg | ConvertTo-Json | Set-Content -Path $ConfigPath -Encoding UTF8 }

Step '檢查設定'
if (-not $cfg.GameDir -or -not (Test-Path (Join-Path $cfg.GameDir 'Data.p4k'))) {
    $default = 'C:\Program Files\Roberts Space Industries\StarCitizen\LIVE'
    if (Test-Path (Join-Path $default 'Data.p4k')) { $cfg.GameDir = $default }
    else {
        $cfg.GameDir = (Read-Host '遊戲的 LIVE 資料夾（裡面有 Data.p4k，例如 D:\Roberts Space Industries\StarCitizen\LIVE）').Trim('" ')
        if (-not (Test-Path (Join-Path $cfg.GameDir 'Data.p4k'))) { Fail ('找不到 {0}\Data.p4k' -f $cfg.GameDir) }
    }
}
Info ('遊戲資料夾：' + $cfg.GameDir)

function Find-Exe([string]$dir, [string[]]$names) {
    foreach ($n in $names) {
        $hit = Get-ChildItem -Path $dir -Recurse -Filter $n -ErrorAction SilentlyContinue | Select-Object -First 1
        if ($hit) { return $hit.FullName }
    }
    return $null
}
if (-not $SkipExtract -and -not $SkipDump) {
    if (-not $cfg.Unp4kDir -or -not (Find-Exe $cfg.Unp4kDir @('unp4k.exe'))) {
        $cfg.Unp4kDir = (Read-Host 'unp4k 解壓縮後的資料夾（裡面有 unp4k.exe）').Trim('" ')
    }
    $Unp4k = Find-Exe $cfg.Unp4kDir @('unp4k.exe')
    $Unforge = Find-Exe $cfg.Unp4kDir @('unforge.exe', 'unforge.cli.exe')
    if (-not $Unp4k -or -not $Unforge) { Fail ('在 {0} 找不到 unp4k.exe 或 unforge.exe' -f $cfg.Unp4kDir) }
    Info ('unp4k：' + $Unp4k)
}

if (-not $cfg.WorkDir) {
    $defaultWork = Join-Path $env:USERPROFILE 'sc-dump'
    $answer = (Read-Host ('工作資料夾（解包檔案放這裡，要 30 GB 左右空間；直接按 Enter 用 {0}）' -f $defaultWork)).Trim('" ')
    $cfg.WorkDir = $(if ($answer) { $answer } else { $defaultWork })
}
New-Item -ItemType Directory -Force -Path $cfg.WorkDir | Out-Null
Info ('工作資料夾：' + $cfg.WorkDir)

$ApiKey = ''
if (-not $NoUpload) {
    if ($cfg.ApiKeyProtected) {
        try {
            $secure = ConvertTo-SecureString $cfg.ApiKeyProtected
            $ApiKey = [Runtime.InteropServices.Marshal]::PtrToStringBSTR([Runtime.InteropServices.Marshal]::SecureStringToBSTR($secure))
        } catch { $ApiKey = '' }
    }
    if (-not $ApiKey.StartsWith('sct_')) {
        $secure = Read-Host '網站的 API 金鑰（sct_ 開頭，權限 scdump:write；輸入時不會顯示）' -AsSecureString
        $ApiKey = [Runtime.InteropServices.Marshal]::PtrToStringBSTR([Runtime.InteropServices.Marshal]::SecureStringToBSTR($secure)).Trim()
        if (-not $ApiKey.StartsWith('sct_')) { Fail 'API 金鑰要是 sct_ 開頭' }
        $cfg.ApiKeyProtected = ConvertFrom-SecureString (ConvertTo-SecureString $ApiKey -AsPlainText -Force)
    }
}
Save-Config

# ── 遊戲版本 ─────────────────────────────────────────
Step '讀取遊戲版本'
$branch = ''
$change = ''
$manifest = Join-Path $cfg.GameDir 'build_manifest.id'
if (Test-Path $manifest) {
    try {
        $m = (Get-Content $manifest -Raw | ConvertFrom-Json).Data
        $branch = [string]$m.Branch
        $change = [string]$m.RequestedP4ChangeNum
        if (-not $Version -and $branch -match '(\d+\.\d+(\.\d+)?)') { $Version = $Matches[1] }
    } catch { Warn '讀不懂 build_manifest.id' }
}
if (-not $Version) { $Version = (Read-Host '讀不到遊戲版本，請輸入（例如 5.0.1）').Trim() }
if ($Version -notmatch '^\d+\.\d+') { Fail ('版本格式不對：' + $Version) }
Info ('遊戲版本：{0}（{1}{2}）' -f $Version, $branch, $(if ($change) { '，build ' + $change } else { '' }))
$stamp = '{0}|{1}' -f $Version, $change
if ($cfg.LastUploaded -eq $stamp -and -not $NoUpload -and -not $SkipDump) {
    $again = Read-Host '這個版本已經上傳過了，要重做一次嗎？(y/N)'
    if ($again -notmatch '^[yY]') { Info '沒有做任何事。'; exit 0 }
}

# ── ScDataDumper ─────────────────────────────────────
$Dumper = Join-Path $cfg.WorkDir 'ScDataDumper'
$Import = Join-Path $Dumper 'import'
$Export = Join-Path $Dumper 'export'

if (-not $SkipDump) {
    Step '檢查 Docker'
    if (-not (Has-Command 'docker')) { Fail '找不到 docker：請先安裝 Docker Desktop 並打開它' }
    if ((Invoke-Quiet { docker info }) -ne 0) { Fail 'Docker 沒有在執行：請打開 Docker Desktop，等它顯示 Engine running 再執行一次' }

    Step '更新 ScDataDumper（遊戲改版後作者可能有修正）'
    if (Has-Command 'git') {
        if (Test-Path (Join-Path $Dumper '.git')) { Invoke-Native '更新 ScDataDumper ' { git -C $Dumper pull --ff-only } }
        else {
            if (Test-Path $Dumper) { Remove-Item -Recurse -Force $Dumper }
            Invoke-Native '下載 ScDataDumper ' { git clone --depth 1 $DumperGit $Dumper }
        }
    } else {
        $tmpZip = Join-Path $cfg.WorkDir 'ScDataDumper.zip'
        $tmpDir = Join-Path $cfg.WorkDir 'ScDataDumper-new'
        Invoke-WebRequest -Uri $DumperZip -OutFile $tmpZip -UseBasicParsing
        if (Test-Path $tmpDir) { Remove-Item -Recurse -Force $tmpDir }
        Expand-Archive -Path $tmpZip -DestinationPath $tmpDir
        $inner = Get-ChildItem $tmpDir -Directory | Select-Object -First 1
        $keepImport = Join-Path $cfg.WorkDir 'import-keep'
        if ($SkipExtract -and (Test-Path $Import)) { Move-Item $Import $keepImport }
        if (Test-Path $Dumper) { Remove-Item -Recurse -Force $Dumper }
        Move-Item $inner.FullName $Dumper
        if (Test-Path $keepImport) { Move-Item $keepImport $Import }
        Remove-Item -Recurse -Force $tmpDir, $tmpZip
    }

    if (-not $SkipExtract) {
        Step '解包遊戲資料（unp4k，會花一段時間）'
        if (Test-Path $Import) { Remove-Item -Recurse -Force $Import }
        New-Item -ItemType Directory -Force -Path $Import | Out-Null
        $p4k = Join-Path $cfg.GameDir 'Data.p4k'
        Push-Location $Import
        try {
            foreach ($filter in @('*.xml', '*.ini', '*.socpak')) {
                Info ('解出 ' + $filter)
                Invoke-Native ('unp4k（{0}）' -f $filter) { & $Unp4k $p4k $filter }
            }
            Step '轉換遊戲資料庫（unforge）'
            Invoke-Native 'unforge ' { & $Unforge '.' }
        } finally { Pop-Location }
    } elseif (-not (Test-Path $Import)) { Fail '沒有上次解包的檔案，不能用 -SkipExtract' }

    Step '輸出 JSON（ScDataDumper，會花一段時間）'
    if (Test-Path $Export) { Remove-Item -Recurse -Force $Export }
    New-Item -ItemType Directory -Force -Path $Export | Out-Null
    Push-Location $Dumper
    try {
        Invoke-Native '啟動 ScDataDumper ' { docker compose up -d --build --force-recreate }
        Invoke-Native 'ScDataDumper 輸出 ' { docker compose exec -T scdatadumper php cli.php load:data import export --overwrite }
        Invoke-Quiet { docker compose stop } | Out-Null
    } finally { Pop-Location }
}

# ── 打包 ─────────────────────────────────────────────
Step '打包網站要用的檔案'
$Stage = Join-Path $cfg.WorkDir 'upload'
$Zip = Join-Path $cfg.WorkDir ('sc-dump-{0}.zip' -f $Version)
if (Test-Path $Stage) { Remove-Item -Recurse -Force $Stage }
New-Item -ItemType Directory -Force -Path $Stage | Out-Null
$utf8 = New-Object System.Text.UTF8Encoding($false)
# 任務：ScDataDumper 把每個合約輸出成 contracts/*.json，串成一行一筆的 contracts.jsonl（網站只收這一個檔）
$contractsDir = Join-Path $Export 'contracts'
if (Test-Path $contractsDir) {
    $contractFiles = @(Get-ChildItem -Path $contractsDir -Filter '*.json' -Recurse -File)
    Info ('串接 {0} 個合約檔 → contracts.jsonl' -f $contractFiles.Count)
    $writer = New-Object System.IO.StreamWriter((Join-Path $Export 'contracts.jsonl'), $false, $utf8)
    try {
        foreach ($cf in $contractFiles) {
            # JSON 字串裡不會有真的換行，拿掉換行就是一行（排版用的空白留著不影響）
            $text = ([IO.File]::ReadAllText($cf.FullName)) -replace "[\r\n]+", ''
            $writer.WriteLine('{"path":' + (ConvertTo-Json ('contracts/' + $cf.Name)) + ',"data":' + $text + '}')
        }
    } finally { $writer.Close() }
}
$found = 0
foreach ($f in $Files) {
    $src = Join-Path $Export ($f -replace '/', '\')
    if (Test-Path $src) {
        $dest = Join-Path $Stage ($f -replace '/', '\')
        New-Item -ItemType Directory -Force -Path (Split-Path -Parent $dest) | Out-Null
        Copy-Item $src $dest
        $found++
    } else { Warn ('ScDataDumper 沒有輸出 ' + $f + '（網站這個檔會改用其他來源）') }
}
if ($found -eq 0) { Fail ('在 {0} 找不到任何要上傳的檔案' -f $Export) }
$versionInfo = [ordered]@{ version = $Version; branch = $branch; change = $change;
    generated_at = (Get-Date).ToUniversalTime().ToString('yyyy-MM-ddTHH:mm:ssZ'); tool = 'ScDataDumper' }
[IO.File]::WriteAllText((Join-Path $Stage '_version.json'), ($versionInfo | ConvertTo-Json), $utf8)
if (Test-Path $Zip) { Remove-Item -Force $Zip }
Add-Type -AssemblyName System.IO.Compression.FileSystem
[IO.Compression.ZipFile]::CreateFromDirectory($Stage, $Zip, [IO.Compression.CompressionLevel]::Optimal, $false)
Remove-Item -Recurse -Force $Stage
Info ('{0} 個檔案，壓縮檔 {1:N1} MB：{2}' -f $found, ((Get-Item $Zip).Length / 1MB), $Zip)

if (-not $KeepFiles -and -not $SkipDump -and (Test-Path $Import)) {
    Info '刪掉解包出來的原始檔（加 -KeepFiles 可以保留）'
    Remove-Item -Recurse -Force $Import
}

# ── 上傳 ─────────────────────────────────────────────
if ($NoUpload) { Step '完成（沒有上傳）'; exit 0 }
Step ('上傳到 ' + $ServerUrl)
if (-not (Has-Command 'curl.exe')) { Fail '找不到 curl.exe（Windows 10 1803 以後內建）' }
$respFile = Join-Path $cfg.WorkDir 'upload-response.json'
$syncFlag = $(if ($NoSync) { '0' } else { '1' })
$code = & curl.exe -sS --max-time 1800 -o $respFile -w '%{http_code}' -H ('X-API-Key: ' + $ApiKey) `
    -F ('file=@{0};type=application/zip' -f $Zip) -F ('sync=' + $syncFlag) ($ServerUrl + '/item/scdump/upload')
if ($LASTEXITCODE -ne 0) { Fail ('上傳失敗（curl 結束代碼 {0}），壓縮檔留在 {1}，可以加 -SkipDump 重新上傳' -f $LASTEXITCODE, $Zip) }
$body = $null
try { $body = Get-Content $respFile -Raw -Encoding UTF8 | ConvertFrom-Json } catch { }
Remove-Item -Force $respFile -ErrorAction SilentlyContinue
if ($code -ne '200' -or -not $body.success) {
    $msg = $(if ($body.message) { $body.message } else { 'HTTP ' + $code })
    Fail ('網站沒有收下：{0}（壓縮檔留在 {1}，可以加 -SkipDump 重新上傳）' -f $msg, $Zip)
}
$cfg.LastUploaded = $stamp
Save-Config
Remove-Item -Force $Zip
Step '完成'
Info ('網站已收到 {0}（{1} 個檔案）' -f $body.data.version, @($body.data.files).Count)
if (@($body.data.missing).Count) { Warn ('缺少：' + (@($body.data.missing) -join '、')) }
if (@($body.dispatched).Count) { Info ('已開始同步：' + (@($body.dispatched) -join '、')) }
elseif (-not $NoSync) { Info '同步項目正在跑或排隊中，跑完後下一輪會用新的資料' }
