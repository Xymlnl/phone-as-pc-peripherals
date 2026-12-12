# 从本机（回环地址）取配对码。
# 只有电脑上自己运行才能拿到，局域网里别人访问 /api/paircode 会被拒绝。
$ErrorActionPreference = 'SilentlyContinue'
$ProgressPreference = 'SilentlyContinue'

for ($i = 0; $i -lt 15; $i++) {
    try {
        $r = Invoke-RestMethod -Uri 'http://127.0.0.1:8787/api/paircode' -TimeoutSec 3 -UseBasicParsing
        if ($r -and $r.enabled -eq $false) {
            # 配对鉴权被 --no-auth 关掉了：别打印随机码，给个明确标记
            Write-Output '__OFF__'
            exit 0
        }
        if ($r -and $r.code) {
            Write-Output $r.code
            exit 0
        }
        if ($r -and $r.ok -eq $false) {
            # 鉴权被关掉了之类的，不用再等
            Write-Output ''
            exit 0
        }
    } catch {
    }
    Start-Sleep -Milliseconds 800
}
Write-Output ''
exit 0