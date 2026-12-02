# 破万卷 v1.0.0 · Edge 调试端口一键助手（方案B默认：主 Edge CDP，端口 9222）
# 实测依据（2026-12-02，本机 Edge 158.0.4370.45）：有头模式下默认 user-data-dir 会静默忽略
# --remote-debugging-port；本脚本用 junction 路径表象绕过（同一份真实档案、同一份登录态，
# 零复制、无需管理员）。详见 evidence\bili-cc\Edge158-调试端口实测.md。
# 第4轮修复（t53u 根因）：启动增强/自启动让无窗口后台 msedge 在关窗后不退出，旧版只等 30s
# 就超时退出，且 junction 在等待通过之后才创建 → 用户输 Y 后既没建联接也没带参重启，窗口一闪而过。
# 现在：① 全程写日志 %LOCALAPPDATA%\PoWanJuan\edge-debug-helper.log（追加、带时间戳；
#         不记 cookie/令牌/页面标题，本机个人路径以 %LOCALAPPDATA% 写法记录）；
#       ② junction 先于关闭流程创建（后面失败也留下可复用联接）；
#       ③ 残留进程列出后再问一次 Y/N，Y 才仅结束「无窗口且映像路径=本机 Edge」的 msedge.exe
#         （Stop-Process -Id 单进程结束，不结束进程树、不用外部强制结束工具；有窗口的绝不强杀；
#          绝不触碰任何非 msedge 进程，尤其豆包 doubao*/DoubaoWork）；
#       ④ 结束后立刻带参启动，再等最多 10s 确认旧进程退出并记录被抢先拉起的实例；
#         端口最多轮询 20s，失败给出原因分类（残留进程/被合并进已有实例/档案被占用/未知）；
#       ⑤ 退出前等待按键（交互且未带 -Force/-NoPause 时），.cmd 另有 pause；
#       ⑥ 启动增强/后台运行只读诊断（Run 键/无窗口后台进程/Local State startup_boost/
#         Preferences background_mode），只提示去 edge://settings/system 关闭，绝不自动改注册表/设置/策略。
# 安全不变量：无用户 Y（或 -Force）绝不关闭/重启 Edge；-CheckOnly/-WhatIf 绝不触碰进程；
# 不使用外部强制结束工具、不结束进程树。退出码：0 成功/已可用/干跑/快捷方式；1 首次确认未通过；
# 2 CheckOnly 端口不可用；3 残留无法安全清理；4 重启后 20s 端口未监听；5 junction 创建/校验失败。
[CmdletBinding(SupportsShouldProcess = $true, ConfirmImpact = 'High')]
param(
    [int]$Port = 9222,
    [switch]$Force,          # 跳过交互确认（等同使用者已确认；自动化/干跑测试用）
    [switch]$CheckOnly,      # 只探测端口并报告（含启动增强只读诊断），绝不触碰 Edge
    [switch]$CreateShortcut, # 只创建桌面快捷方式「Edge（破万卷调试）」（同参数），不重启 Edge
    [string]$UserDataDir,    # 高级：显式指定非默认档案目录（如方案A专用档）
    [switch]$NoJunction,     # 高级：按字面默认档启动（Edge158 有头已知无效，仅供复核）
    [switch]$NoPause         # 退出前不等待按键（自动化用；交互默认会停住等按键）
)

$ErrorActionPreference = 'Stop'
$ScriptVersion = '1.0.0'

$edgeCandidates = @(
    (Join-Path ${env:ProgramFiles(x86)} 'Microsoft\Edge\Application\msedge.exe'),
    (Join-Path $env:ProgramFiles 'Microsoft\Edge\Application\msedge.exe')
)
$edge = $edgeCandidates | Where-Object { Test-Path -LiteralPath $_ } | Select-Object -First 1
$realUserData = Join-Path $env:LOCALAPPDATA 'Microsoft\Edge\User Data'
$junctionDir = Join-Path $env:LOCALAPPDATA 'PoWanJuan\edge-debug-profile'
$logDir = Join-Path $env:LOCALAPPDATA 'PoWanJuan'
$logPath = Join-Path $logDir 'edge-debug-helper.log'

# ---- 日志与退出（每一步追加时间戳日志；日志失败不阻断主流程） ----
function Format-LogPath([string]$Text) {
    # 日志/输出里把 %LOCALAPPDATA% 前缀的本机个人路径写成环境变量形式，避免个人绝对路径扩散
    if (-not $Text -or -not $env:LOCALAPPDATA) { return $Text }
    $pattern = [regex]::Escape($env:LOCALAPPDATA)
    return [regex]::Replace($Text, $pattern, '%LOCALAPPDATA%', [System.Text.RegularExpressions.RegexOptions]::IgnoreCase)
}

function Write-Log([string]$Message) {
    try {
        # -WhatIf:$false 保证干跑时也写日志（Add-Content/New-Item 默认会跟随 WhatIf 被抑制）
        if (-not (Test-Path -LiteralPath $logDir)) {
            New-Item -ItemType Directory -Path $logDir -Force -WhatIf:$false -Confirm:$false | Out-Null
        }
        $line = '{0} {1}' -f (Get-Date -Format 'yyyy-MM-dd HH:mm:ss'), (Format-LogPath $Message)
        Add-Content -LiteralPath $logPath -Value $line -Encoding UTF8 -WhatIf:$false -Confirm:$false
    } catch { }
}

function Test-Interactive {
    try {
        return ([Environment]::UserInteractive -and -not [Console]::IsInputRedirected)
    } catch { return $false }
}

function Wait-ExitPause {
    if ($Force -or $NoPause) { return }
    if (-not (Test-Interactive)) { return }   # 非交互（管道/自动化）不等待，避免挂起
    try {
        Write-Output ''
        [void](Read-Host '按回车键退出（窗口不会一闪而过）')
    } catch { }
}

function Exit-Helper([int]$Code) {
    Write-Log "退出码 $Code"
    Wait-ExitPause
    exit $Code
}

function Test-DebugPort([int]$p) {
    try {
        $r = Invoke-RestMethod -Uri "http://127.0.0.1:$p/json/version" -TimeoutSec 3
        return @{ available = $true; browser = [string]$r.Browser }
    }
    catch {
        return @{ available = $false; browser = '' }
    }
}

# ---- 纯函数：残留进程命令行摘要（只保留诊断相关开关，绝不回显 URL/标题/令牌） ----
function Get-EdgeCmdSummary([string]$CommandLine) {
    if (-not $CommandLine) { return '(命令行不可读)' }
    $parts = @()
    if ($CommandLine -match '--type=([a-zA-Z-]+)') { $parts += "--type=$($Matches[1])" }
    if ($CommandLine -match '--no-startup-window') { $parts += '--no-startup-window' }
    if ($CommandLine -match '--remote-debugging-port=(\d+)') { $parts += "--remote-debugging-port=$($Matches[1])" }
    if ($CommandLine -match '--user-data-dir=') { $parts += '--user-data-dir=(已设置)' }
    if ($parts.Count -eq 0) { return '(无诊断相关开关)' }
    return ($parts -join ' ')
}

# ---- 纯函数：可安全结束的残留 Edge 后台进程过滤（单测用合成对象调用，不查询真实进程） ----
# 规则：映像名必须是 msedge(.exe)；映像路径必须=本机 Edge 可执行文件；MainWindowHandle 必须=0。
# 有窗口的、非 msedge 的（尤其豆包 doubao*/DoubaoWork）、路径不符/不可读的一律排除。
function Select-EdgeKillable {
    param([object[]]$Processes, [string]$EdgePath)
    $result = @()
    if (-not $EdgePath) { return $result }
    foreach ($p in @($Processes)) {
        if ($null -eq $p) { continue }
        $name = [string]$p.Name
        if ($name -notmatch '^msedge(\.exe)?$') { continue }
        $path = [string]$p.Path
        if (-not $path) { continue }
        if ($path.TrimEnd('\') -ine $EdgePath.TrimEnd('\')) { continue }
        if ([int64]$p.MainWindowHandle -ne 0) { continue }
        $result += $p
    }
    return $result
}

# ---- 只读枚举 msedge 进程信息（不触碰任何进程） ----
function Get-EdgeProcessInfo {
    $result = @()
    foreach ($p in @(Get-Process msedge -ErrorAction SilentlyContinue)) {
        $path = $null
        try { $path = $p.Path } catch { $path = $null }
        $result += [pscustomobject]@{
            Id = $p.Id
            Name = $p.Name
            Path = $path
            MainWindowHandle = [int64]$p.MainWindowHandle
        }
    }
    return $result
}

function Get-ResidualCommandLine([int]$ProcId) {
    try {
        $ci = Get-CimInstance Win32_Process -Filter "ProcessId=$ProcId" -ErrorAction SilentlyContinue
        return Get-EdgeCmdSummary ([string]$ci.CommandLine)
    } catch { return '(命令行不可读)' }
}

# ---- 只读诊断：启动增强/后台运行（绝不修改注册表/设置/策略） ----
function Get-StartupBoostDiagnosis {
    $findings = @()
    try {
        $runKey = Get-ItemProperty -Path 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Run' -ErrorAction SilentlyContinue
        if ($runKey) {
            foreach ($prop in $runKey.PSObject.Properties) {
                if ($prop.Name -like 'MicrosoftEdgeAutoLaunch*' -and [string]$prop.Value -match '--no-startup-window') {
                    $findings += "注册表自启动项 $($prop.Name) 含 --no-startup-window（Edge 启动增强/自启动会在登录或关窗后拉起无窗口后台实例）"
                }
            }
        }
    } catch { }
    $bg = @(Get-EdgeProcessInfo | Where-Object { $_.MainWindowHandle -eq 0 })
    if ($bg.Count -gt 0) {
        $findings += "当前有 $($bg.Count) 个无窗口 msedge 后台进程（启动增强/后台扩展可能让 Edge 关窗后不退出）"
    }
    try {
        $lsPath = Join-Path $realUserData 'Local State'
        if (Test-Path -LiteralPath $lsPath) {
            $ls = Get-Content -LiteralPath $lsPath -Raw -Encoding UTF8 | ConvertFrom-Json
            if ($ls.startup_boost -and $ls.startup_boost.enabled -ne $false) {
                $findings += 'Local State 存在 startup_boost 节点且未显式关闭（启动增强可能默认开启）'
            }
        }
    } catch { }
    try {
        $prefPath = Join-Path $realUserData 'Default\Preferences'
        if (Test-Path -LiteralPath $prefPath) {
            $pref = Get-Content -LiteralPath $prefPath -Raw -Encoding UTF8 | ConvertFrom-Json
            if ($pref.background_mode -and $pref.background_mode.enabled -ne $false) {
                $findings += '档案 Preferences 存在 background_mode 且未显式关闭（关窗后后台应用可能继续运行）'
            }
        }
    } catch { }
    return $findings
}

function Write-StartupBoostAdvice([object[]]$Findings) {
    if ($Findings -and $Findings.Count -gt 0) {
        Write-Output '[诊断] 检测到可能让 Edge 关窗后不退出的因素（只读检查）：'
        foreach ($f in $Findings) {
            Write-Output "  - $f"
            Write-Log "启动增强诊断：$f"
        }
        Write-Output '建议：到 edge://settings/system 关闭「启动增强」与「关闭 Microsoft Edge 后继续运行后台扩展和应用」，然后重跑本助手。'
    } else {
        Write-Output '[诊断] 未检测到启动增强/后台运行迹象（只读检查）。若重启后端口仍不开，可到 edge://settings/system 检查「启动增强」与「关闭 Microsoft Edge 后继续运行后台扩展和应用」。'
        Write-Log '启动增强诊断：未检测到迹象'
    }
    Write-Output '本脚本只提示，绝不自动修改注册表/设置/策略。'
}

function Ensure-Junction {
    if (Test-Path -LiteralPath $junctionDir) {
        $item = Get-Item -LiteralPath $junctionDir -Force
        if ($item.LinkType -ne 'Junction') {
            throw "已存在同名普通目录：$(Format-LogPath $junctionDir)。请手动处理后重试（本脚本不删除任何已有目录）。"
        }
        $target = @($item.Target)[0]
        if ($target -and ($target.TrimEnd('\') -ne $realUserData.TrimEnd('\'))) {
            throw "junction 目标不符：$(Format-LogPath $target)（期望 $(Format-LogPath $realUserData)）。请手动处理后重试。"
        }
        Write-Log "junction 已存在且目标相符：$(Format-LogPath $junctionDir)"
        return
    }
    if ($WhatIfPreference) {
        [void]$PSCmdlet.ShouldProcess((Format-LogPath $junctionDir), "创建目录 junction → $(Format-LogPath $realUserData)（零复制，保留登录态）")
        return
    }
    New-Item -ItemType Directory -Path (Split-Path -Parent $junctionDir) -Force | Out-Null
    New-Item -ItemType Junction -Path $junctionDir -Target $realUserData | Out-Null
    Write-Output "已创建 junction：$(Format-LogPath $junctionDir) → $(Format-LogPath $realUserData)"
    Write-Log "junction 已创建：$(Format-LogPath $junctionDir) → $(Format-LogPath $realUserData)"
}

function Get-LaunchArgs {
    $a = @("--remote-debugging-port=$Port", '--restore-last-session',
           '--no-first-run', '--no-default-browser-check')
    if ($UserDataDir) { $a += "--user-data-dir=`"$UserDataDir`"" }
    elseif (-not $NoJunction) { $a += "--user-data-dir=`"$junctionDir`"" }
    return $a
}

function Start-EdgeWithArgs {
    $launchArgs = Get-LaunchArgs
    Start-Process -FilePath $edge -ArgumentList $launchArgs
    $line = '"' + $edge + '" ' + ($launchArgs -join ' ')
    Write-Log "已带参启动：$line"
    Write-Output '已带调试参数重启 Edge（同一份真实档案，登录态保留）。'
}

# ============================================================================
# 主流程：仅直接运行时执行。点源加载（. .\edge-debug-helper.ps1）只定义函数与变量，
# 供单测以合成对象安全调用纯函数，绝不进入关闭/结束/启动流程。
# ============================================================================
if ($MyInvocation.InvocationName -ne '.') {
    if (-not $edge) { throw '找不到 Edge 可执行文件（标准安装路径）。' }
    Write-Log "==== helper v$ScriptVersion 启动 ==== 参数：Port=$Port Force=$Force CheckOnly=$CheckOnly CreateShortcut=$CreateShortcut NoJunction=$NoJunction NoPause=$NoPause WhatIf=$WhatIfPreference UserDataDir=$UserDataDir"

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
            Write-Log "桌面快捷方式已创建：$lnkPath"
        }
        Exit-Helper 0
    }

    # ---- 探测端口 ----
    $status = Test-DebugPort $Port
    Write-Log "探测 127.0.0.1:$Port => available=$($status.available) browser=$($status.browser)"
    if ($status.available) {
        Write-Output "调试端口可用：127.0.0.1:$Port（$($status.browser)）。无需重启 Edge。"
        Exit-Helper 0
    }

    # ---- 只读诊断（-CheckOnly 也打印） ----
    $diag = @(Get-StartupBoostDiagnosis)
    if ($CheckOnly) {
        Write-Output "调试端口不可用：127.0.0.1:$Port 未监听（主 Edge 未带调试端口启动）。"
        Write-StartupBoostAdvice $diag
        Write-Output '开启方法：去掉 -CheckOnly 运行 edge-debug-helper.ps1（会先征得确认再重启 Edge）；或完全关闭 Edge 后用桌面「Edge（破万卷调试）」快捷方式。'
        Exit-Helper 2
    }

    # ---- 重启流程：明确告知 + 必须确认 ----
    Write-Output '== 破万卷 · Edge 调试端口助手 =='
    Write-Output "现状：127.0.0.1:$Port 未监听（主 Edge 未带调试端口启动）。"
    Write-Output '需要重启 Edge 才能开启调试端口：会关闭当前所有 Edge 窗口。'
    Write-Output 'Edge 的「启动时恢复上次会话」（--restore-last-session）可恢复标签；请先保存网页里未保存的内容。'
    Write-Output '启动方式：同一份真实档案（junction 路径表象，绕过 Edge158 默认档调试限制），登录态保留。'
    Write-StartupBoostAdvice $diag
    if (-not $Force -and -not $WhatIfPreference) {
        $answer = $null
        try { $answer = Read-Host '确认关闭并重启 Edge？(Y/N)' }
        catch { $answer = $null }  # 非交互环境无法提问＝未确认
        Write-Log "首次确认回答=$(if ($answer) { $answer } else { '(无/非交互)' })"
        if (-not $answer -or $answer -notmatch '^[Yy]') {
            Write-Output '已取消：未关闭任何窗口，未触碰任何进程。（非交互环境请加 -Force 表示已确认）'
            Exit-Helper 1
        }
    } else {
        Write-Log "首次确认跳过（Force=$Force WhatIf=$WhatIfPreference）"
    }

    # ---- 步骤A：先建 junction（必须先于关闭流程；后面即使失败也留下可复用联接） ----
    if (-not $UserDataDir -and -not $NoJunction) {
        try {
            Ensure-Junction
        } catch {
            Write-Output "失败：junction 无法创建/校验：$_"
            Write-Output '下一步：按提示手动处理同名目录或目标后重跑；本脚本不删除任何已有目录。'
            Write-Log "junction 失败：$_"
            Exit-Helper 5
        }
    }
    # -WhatIf 干跑：只打印将做什么，绝不触碰进程（真实确认门是上面的 Read-Host/-Force，
    # 这里不再触发 ShouldProcess 的二次弹窗，避免重复确认）
    if ($WhatIfPreference) {
        [void]$PSCmdlet.ShouldProcess('Edge 主窗口', "关闭所有 Edge 主窗口并带调试端口 $Port 重启")
        Write-Log 'WhatIf 干跑结束：未触碰任何进程'
        Exit-Helper 0
    }

    # ---- 步骤B：只正常关闭主窗口，绝不强杀有窗口进程 ----
    $infos = @(Get-EdgeProcessInfo)
    $windowed = @($infos | Where-Object { $_.MainWindowHandle -ne 0 })
    $windowlessCount = @($infos | Where-Object { $_.MainWindowHandle -eq 0 }).Count
    Write-Log "关闭前：msedge 总数=$($infos.Count) 有窗口=$($windowed.Count) 无窗口=$windowlessCount"
    foreach ($w in $windowed) {
        $p = Get-Process -Id $w.Id -ErrorAction SilentlyContinue
        if ($p) {
            $closed = $p.CloseMainWindow()
            Write-Log "CloseMainWindow PID=$($w.Id) 有窗口=是 结果=$closed"
        }
    }
    $deadline = (Get-Date).AddSeconds(30)
    while ((Get-Date) -lt $deadline) {
        $left = @(Get-Process msedge -ErrorAction SilentlyContinue)
        if ($left.Count -eq 0) { break }
        Start-Sleep -Milliseconds 800
    }
    $left = @(Get-Process msedge -ErrorAction SilentlyContinue)
    Write-Log "等待30s后：剩余 msedge=$($left.Count)"

    $oldPids = @()
    if ($left.Count -gt 0) {
        # ---- 残留分支：列出残留 → 再问一次 Y/N → Y 才仅结束无窗口 Edge 后台 ----
        $infos = @(Get-EdgeProcessInfo)
        Write-Output "超时：仍有 $($infos.Count) 个 Edge 进程（可能是启动增强/后台扩展仍持有档案）。"
        Write-Output '残留清单（PID | 有无窗口 | 命令行摘要）：'
        foreach ($p in $infos) {
            $hasWin = $(if ($p.MainWindowHandle -ne 0) { '有' } else { '无' })
            $cmd = Get-ResidualCommandLine $p.Id
            Write-Output ("  {0} | 窗口={1} | {2}" -f $p.Id, $hasWin, $cmd)
            Write-Log "残留 PID=$($p.Id) 有窗口=$hasWin 命令行=$cmd"
        }
        Write-StartupBoostAdvice @(Get-StartupBoostDiagnosis)
        $answer2 = $null
        if (-not $Force) {
            try { $answer2 = Read-Host '仅结束上述【无窗口】的 Edge 后台进程？（有窗口的绝不强杀，非 Edge 进程绝不触碰）(Y/N)' }
            catch { $answer2 = $null }
        }
        Write-Log "二次确认回答=$(if ($answer2) { $answer2 } else { '(无/非交互)' }) Force=$Force"
        if (-not $Force -and (-not $answer2 -or $answer2 -notmatch '^[Yy]')) {
            Write-Output '二次确认未通过：未结束任何进程。请手动关闭 Edge（右键任务栏 Edge 图标 →「关闭 Microsoft Edge」）后重跑。'
            Exit-Helper 3
        }
        $infos = @(Get-EdgeProcessInfo)
        $windowed = @($infos | Where-Object { $_.MainWindowHandle -ne 0 })
        if ($windowed.Count -gt 0) {
            $wpids = ($windowed | ForEach-Object { $_.Id }) -join ', '
            Write-Output "仍有 $($windowed.Count) 个带窗口的 Edge 进程（PID：$wpids）。本脚本绝不强杀有窗口进程。"
            Write-Output '请手动关闭这些窗口（或右键任务栏 Edge 图标 →「关闭 Microsoft Edge」）后重跑。'
            Write-Log "二次确认后仍有窗口进程，退出：PID=$wpids"
            Exit-Helper 3
        }
        $killable = @(Select-EdgeKillable -Processes $infos -EdgePath $edge)
        $unknown = @($infos | Where-Object { $killable -notcontains $_ })
        if ($unknown.Count -gt 0) {
            $upids = ($unknown | ForEach-Object { $_.Id }) -join ', '
            Write-Output "有 $($unknown.Count) 个 msedge 进程无法确认归属（映像路径不符或不可读，PID：$upids），为安全起见不结束。"
            Write-Output '请手动处理后重跑。本脚本只结束映像路径=本机 Edge 且无窗口的后台进程。'
            Write-Log "归属不明进程不结束：PID=$upids"
            Exit-Helper 3
        }
        $oldPids = @($infos | ForEach-Object { $_.Id })
        foreach ($k in $killable) {
            # 结束前逐个复核：仍有窗口/路径不符/已退出 → 跳过（绝不强杀）
            $live = Get-Process -Id $k.Id -ErrorAction SilentlyContinue
            if (-not $live) { Write-Log "结束前复核 PID=$($k.Id)：已自行退出，跳过"; continue }
            $livePath = $null
            try { $livePath = $live.Path } catch { }
            if ($live.MainWindowHandle -ne 0 -or -not $livePath -or ($livePath.TrimEnd('\') -ine $edge.TrimEnd('\'))) {
                Write-Log "结束前复核 PID=$($k.Id)：出现窗口或路径不符，跳过（绝不强杀）"
                continue
            }
            try {
                Stop-Process -Id $k.Id -Force -ErrorAction Stop
                Write-Log "已结束无窗口后台 PID=$($k.Id) 有窗口=否 映像=Edge"
            } catch {
                Write-Log "结束 PID=$($k.Id) 失败：$_"
            }
        }
        $afterKill = @(Get-EdgeProcessInfo)
        $stillWindowed = @($afterKill | Where-Object { $_.MainWindowHandle -ne 0 })
        if ($stillWindowed.Count -gt 0) {
            Write-Output '结束过程中出现/残留带窗口 Edge 进程，绝不强杀；请手动关闭后重跑。'
            Write-Log "结束后出现窗口进程，退出：PID=$(($stillWindowed | ForEach-Object { $_.Id }) -join ',')"
            Exit-Helper 3
        }
        # 结束后立刻（同一秒内）带参启动，抢在自启动重新拉起之前
        Start-EdgeWithArgs
        # 再等最多 10s 确认旧进程全退出；记录被抢先拉起的实例
        $deadline10 = (Get-Date).AddSeconds(10)
        while ((Get-Date) -lt $deadline10) {
            $aliveOld = @($oldPids | Where-Object { Get-Process -Id $_ -ErrorAction SilentlyContinue })
            if ($aliveOld.Count -eq 0) { break }
            Start-Sleep -Milliseconds 500
        }
        $aliveOld = @($oldPids | Where-Object { Get-Process -Id $_ -ErrorAction SilentlyContinue })
        Write-Log "结束后等待10s：旧进程未退出=$($aliveOld.Count)$(if ($aliveOld.Count) { ' PID=' + ($aliveOld -join ',') })"
        $foreign = @(Get-CimInstance Win32_Process -Filter "Name='msedge.exe'" -ErrorAction SilentlyContinue |
            Where-Object { $_.CommandLine -match '--no-startup-window' -and $_.CommandLine -notmatch "--remote-debugging-port=$Port\b" })
        if ($foreign.Count -gt 0) {
            Write-Log "检测到被抢先拉起/自启动残留实例（--no-startup-window 且无本脚本调试参数）：PID=$(($foreign | ForEach-Object { $_.ProcessId }) -join ',')"
        }
    } else {
        # ---- 无残留：直接带参重启（junction 已在步骤A建好） ----
        Start-EdgeWithArgs
    }

    # ---- 步骤C：端口最多轮询 20s，成功/失败都明确报告 ----
    $ok = $false
    $s = @{ available = $false; browser = '' }
    for ($i = 0; $i -lt 20; $i++) {
        Start-Sleep -Seconds 1
        $s = Test-DebugPort $Port
        if ($s.available) {
            $ok = $true
            Write-Log "端口轮询：第$($i+1)次尝试可用 browser=$($s.browser)"
            break
        }
    }
    if (-not $ok) { Write-Log '端口轮询：20s 内未监听' }
    if ($ok) {
        Write-Output "成功：调试端口就绪 127.0.0.1:$Port（$($s.browser)）；标签经 --restore-last-session 恢复。"
        Write-Output '下一步：在 Edge 里确认 B站已登录，然后运行 python po-wan-juan\scripts\bili_cc.py check 验证登录态。'
        Exit-Helper 0
    }

    # ---- 失败归因（只读取证）：残留进程/被合并进已有实例/档案被占用/未知 ----
    $aliveOld = @($oldPids | Where-Object { Get-Process -Id $_ -ErrorAction SilentlyContinue })
    $ci = @(Get-CimInstance Win32_Process -Filter "Name='msedge.exe'" -ErrorAction SilentlyContinue | Select-Object ProcessId, CommandLine)
    $foreign = @($ci | Where-Object { $_.CommandLine -match '--no-startup-window' -and $_.CommandLine -notmatch "--remote-debugging-port=$Port\b" })
    $ownFlag = @($ci | Where-Object { $_.CommandLine -match "--remote-debugging-port=$Port\b" })
    $otherMain = @($ci | Where-Object { $_.CommandLine -notmatch '--type=' -and $_.CommandLine -notmatch "--remote-debugging-port=$Port\b" -and
        ($_.CommandLine -notmatch '--user-data-dir=' -or $_.CommandLine -match [regex]::Escape($junctionDir) -or $_.CommandLine -match [regex]::Escape($realUserData)) })
    $reason = '未知'; $detail = ''; $next = ''
    if ($aliveOld.Count -gt 0 -or $foreign.Count -gt 0) {
        $reason = '残留进程'
        $parts = @()
        if ($aliveOld.Count -gt 0) { $parts += "旧进程未退出 PID=$($aliveOld -join ',')" }
        if ($foreign.Count -gt 0) { $parts += "自启动/后台实例（--no-startup-window，无调试参数）PID=$(($foreign | ForEach-Object { $_.ProcessId }) -join ',')" }
        $detail = ($parts -join '；') + '。'
        $next = '右键任务栏 Edge 图标 →「关闭 Microsoft Edge」；或到 edge://settings/system 关闭「启动增强」与「关闭 Microsoft Edge 后继续运行后台扩展和应用」，然后重跑本助手。'
    } elseif ($ownFlag.Count -eq 0) {
        $reason = '被合并进已有实例'
        $detail = '当前没有任何 msedge 进程携带本脚本的调试参数：启动命令被转发给了已有实例（或新实例已退出）。'
        $next = '完全关闭 Edge（含后台进程）后重跑；建议先到 edge://settings/system 关闭「启动增强」与「关闭 Microsoft Edge 后继续运行后台扩展和应用」。'
    } elseif ($otherMain.Count -gt 0) {
        $reason = '档案被占用'
        $detail = "另有主实例（PID：$(($otherMain | ForEach-Object { $_.ProcessId }) -join ',')）持有同一档案，带参实例无法独占档案开启端口。"
        $next = '关闭占用档案的其他 Edge 实例后重跑；日志见 %LOCALAPPDATA%\PoWanJuan\edge-debug-helper.log。'
    } else {
        $reason = '未知'
        $detail = '带参实例在运行但端口未监听；可能被策略/扩展拦截或启动异常。'
        $next = '查看日志 %LOCALAPPDATA%\PoWanJuan\edge-debug-helper.log；完全关闭 Edge 后重跑；若 9222 被其他程序占用，用 -Port 换端口（并同步 bili.connect_port）。'
    }
    Write-Output "失败：Edge 已重启，但 20s 内端口 $Port 仍未监听。"
    Write-Output "原因分类：$reason。$detail"
    Write-Output "下一步：$next"
    Write-Log "失败归因：$reason $detail"
    Exit-Helper 4
}