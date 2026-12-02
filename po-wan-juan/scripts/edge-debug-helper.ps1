# 破万卷 v1.0.0 · Edge 调试端口一键助手（方案B默认：主 Edge CDP，端口 9222）
# 实测依据（2026-12-02，本机 Edge 158.0.4370.45）：有头模式下默认 user-data-dir 会静默忽略
# --remote-debugging-port；本脚本用 junction 路径表象绕过（同一份真实档案、同一份登录态，
# 零复制、无需管理员）。详见 evidence\bili-cc\Edge158-调试端口实测.md。
# 安全不变量：绝不静默杀进程（不使用任何强制结束进程的命令）；只正常关闭 Edge 主窗口
# (CloseMainWindow) 并等待；重启必须用户确认（交互 Y/N 或 -Force）；超时提示手动关。
[CmdletBinding(SupportsShouldProcess = $true, ConfirmImpact = 'High')]
param(
    [int]$Port = 9222,
    [switch]$Force,          # 跳过交互确认（等同使用者已确认；自动化/干跑测试用）
    [switch]$CheckOnly,      # 只探测端口并报告，绝不触碰 Edge
    [switch]$CreateShortcut, # 只创建桌面快捷方式「Edge（破万卷调试）」（同参数），不重启 Edge
    [string]$UserDataDir,    # 高级：显式指定非默认档案目录（如方案A专用档）
    [switch]$NoJunction      # 高级：按字面默认档启动（Edge158 有头已知无效，仅供复核）
)

$ErrorActionPreference = 'Stop'
$ScriptVersion = '1.0.0'

$edgeCandidates = @(
    (Join-Path ${env:ProgramFiles(x86)} 'Microsoft\Edge\Application\msedge.exe'),
    (Join-Path $env:ProgramFiles 'Microsoft\Edge\Application\msedge.exe')
)
$edge = $edgeCandidates | Where-Object { Test-Path -LiteralPath $_ } | Select-Object -First 1
if (-not $edge) { throw '找不到 Edge 可执行文件（标准安装路径）。' }
$realUserData = Join-Path $env:LOCALAPPDATA 'Microsoft\Edge\User Data'
$junctionDir = Join-Path $env:LOCALAPPDATA 'PoWanJuan\edge-debug-profile'

function Test-DebugPort([int]$p) {
    try {
        $r = Invoke-RestMethod -Uri "http://127.0.0.1:$p/json/version" -TimeoutSec 3
        return @{ available = $true; browser = [string]$r.Browser }
    }
    catch {
        return @{ available = $false; browser = '' }
    }
}

function Ensure-Junction {
    if (Test-Path -LiteralPath $junctionDir) {
        $item = Get-Item -LiteralPath $junctionDir -Force
        if ($item.LinkType -ne 'Junction') {
            throw "已存在同名普通目录：$junctionDir。请手动处理后重试（本脚本不删除任何已有目录）。"
        }
        $target = @($item.Target)[0]
        if ($target -and ($target.TrimEnd('\') -ne $realUserData.TrimEnd('\'))) {
            throw "junction 目标不符：$target（期望 $realUserData）。请手动处理后重试。"
        }
        return
    }
    if ($PSCmdlet.ShouldProcess($junctionDir, "创建目录 junction → $realUserData（零复制，保留登录态）")) {
        New-Item -ItemType Directory -Path (Split-Path -Parent $junctionDir) -Force | Out-Null
        New-Item -ItemType Junction -Path $junctionDir -Target $realUserData | Out-Null
        Write-Output "已创建 junction：$junctionDir → $realUserData"
    }
}

function Get-LaunchArgs {
    $a = @("--remote-debugging-port=$Port", '--restore-last-session',
           '--no-first-run', '--no-default-browser-check')
    if ($UserDataDir) { $a += "--user-data-dir=`"$UserDataDir`"" }
    elseif (-not $NoJunction) { $a += "--user-data-dir=`"$junctionDir`"" }
    return $a
}

# ---- 可选：桌面快捷方式（不重启 Edge） ----
if ($CreateShortcut) {
    if ($PSCmdlet.ShouldProcess('桌面快捷方式「Edge（破万卷调试）」', '创建（带调试端口参数）')) {
        if (-not $UserDataDir -and -not $NoJunction) { Ensure-Junction }
        $desktop = [Environment]::GetFolderPath('Desktop')
        $lnkPath = Join-Path $desktop 'Edge（破万卷调试）.lnk'
        $shell = New-Object -ComObject WScript.Shell
        $sc = $shell.CreateShortcut($lnkPath)
        $sc.TargetPath = $edge
        $sc.Arguments = (Get-LaunchArgs) -join ' '
        $sc.WorkingDirectory = (Split-Path -Parent $edge)
        $sc.Description = '破万卷：带调试端口启动主 Edge（同一档案同一登录态）。若 Edge 已在普通模式运行，请先运行 edge-debug-helper.ps1。'
        $sc.Save()
        Write-Output "已创建快捷方式：$lnkPath"
        Write-Output '以后用这个快捷方式打开 Edge（先确保 Edge 已完全关闭）。任务栏：右键该快捷方式 → 更多 → 固定到任务栏。'
    }
    exit 0
}

# ---- 探测端口 ----
$status = Test-DebugPort $Port
if ($status.available) {
    Write-Output "调试端口可用：127.0.0.1:$Port（$($status.browser)）。无需重启 Edge。"
    exit 0
}
if ($CheckOnly) {
    Write-Output "调试端口不可用：127.0.0.1:$Port 未监听（主 Edge 未带调试端口启动）。"
    Write-Output '开启方法：去掉 -CheckOnly 运行 edge-debug-helper.ps1（会先征得确认再重启 Edge）；或完全关闭 Edge 后用桌面「Edge（破万卷调试）」快捷方式。'
    exit 2
}

# ---- 重启流程：明确告知 + 必须确认 ----
Write-Output '== 破万卷 · Edge 调试端口助手 =='
Write-Output "现状：127.0.0.1:$Port 未监听（主 Edge 未带调试端口启动）。"
Write-Output '需要重启 Edge 才能开启调试端口：会关闭当前所有 Edge 窗口。'
Write-Output 'Edge 的「启动时恢复上次会话」（--restore-last-session）可恢复标签；请先保存网页里未保存的内容。'
Write-Output '启动方式：同一份真实档案（junction 路径表象，绕过 Edge158 默认档调试限制），登录态保留。'
if (-not $Force -and -not $WhatIfPreference) {
    $answer = $null
    try { $answer = Read-Host '确认关闭并重启 Edge？(Y/N)' }
    catch { $answer = $null }  # 非交互环境无法提问＝未确认
    if (-not $answer -or $answer -notmatch '^[Yy]') {
        Write-Output '已取消：未关闭任何窗口，未触碰任何进程。（非交互环境请加 -Force 表示已确认）'
        exit 1
    }
}
if (-not $PSCmdlet.ShouldProcess('Edge 主窗口', "关闭所有 Edge 主窗口并带调试端口 $Port 重启")) {
    exit 0
}

# 只正常关闭主窗口，绝不强杀
$windows = @(Get-Process msedge -ErrorAction SilentlyContinue | Where-Object { $_.MainWindowHandle -ne 0 })
foreach ($w in $windows) { [void]$w.CloseMainWindow() }
$deadline = (Get-Date).AddSeconds(30)
while ((Get-Date) -lt $deadline) {
    $left = @(Get-Process msedge -ErrorAction SilentlyContinue)
    if ($left.Count -eq 0) { break }
    Start-Sleep -Milliseconds 800
}
$left = @(Get-Process msedge -ErrorAction SilentlyContinue)
if ($left.Count -gt 0) {
    Write-Output "超时：仍有 $($left.Count) 个 Edge 进程（可能是启动增强/后台扩展仍持有档案）。"
    Write-Output '本脚本不强杀进程。请手动关闭：右键任务栏 Edge 图标 →「关闭 Microsoft Edge」；'
    Write-Output '或在 Edge 设置关闭「启动增强」与「关闭 Microsoft Edge 后继续运行后台扩展和应用」，然后重跑本脚本。'
    exit 3
}

# 带参重启（同一默认档案）
if (-not $UserDataDir -and -not $NoJunction) { Ensure-Junction }
$launchArgs = Get-LaunchArgs
Start-Process -FilePath $edge -ArgumentList $launchArgs
$ok = $false
$s = @{ available = $false; browser = '' }
for ($i = 0; $i -lt 30; $i++) {
    Start-Sleep -Seconds 1
    $s = Test-DebugPort $Port
    if ($s.available) { $ok = $true; break }
}
if ($ok) {
    Write-Output "成功：调试端口就绪 127.0.0.1:$Port（$($s.browser)）；标签经 --restore-last-session 恢复。"
    Write-Output '下一步：在 Edge 里确认 B站已登录，然后运行 python po-wan-juan\scripts\bili_cc.py check 验证登录态。'
    exit 0
}
Write-Output "失败：Edge 已重启，但 30s 内端口 $Port 仍未监听。"
Write-Output '可能原因：后台进程未完全关闭导致命令被转发；或档案被其他实例占用。请完全关闭 Edge 后重跑本脚本；详见 README 排障。'
exit 4