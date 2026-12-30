# 破万卷 v2.2.0 · 每日投喂提醒（当前用户，无需管理员；周日同一张执行卡合并索取周总结材料）
# 安装/更新会把本脚本与执行卡模板复制到数据目录 runtime\，计划任务指向该副本。
# 点确定后复制到剪贴板的是完整「今日执行卡」（不是两行短句），可供没有前后文的新对话使用。
[CmdletBinding(SupportsShouldProcess = $true, ConfirmImpact = 'Low')]
param(
    [string]$DataRoot,
    [string]$SkillDir,
    [string]$Date,
    [string]$Zip,
    [ValidatePattern('^([01]\d|2[0-3]):[0-5]\d$')]
    [string]$Time = '22:00',
    [int]$Port = 9222,
    [switch]$ShowReminder,
    [switch]$PrintPrompt,
    [switch]$PrintMessage,
    [switch]$PortCheckOnly,
    [switch]$AutoZip,
    [switch]$NoAutoZip,
    [switch]$Uninstall,
    [switch]$Version,
    [switch]$CloseOlderOnly
)

$ErrorActionPreference = 'Stop'
$TaskName = '破万卷-每日投喂提醒'
$ScriptVersion = '2.2.0'
$PlaceholderSkill = '<SKILL目录>'
$PlaceholderRoot = '<数据目录>'
$PlaceholderZip = '<请附上今天的微信聊天导出 zip>'

if ($Version) {
    Write-Output "破万卷提醒脚本 v$ScriptVersion"
    exit 0
}

function Get-TodayDateString {
    if ($Date) { return $Date }
    return (Get-Date).ToString('yyyy-MM-dd')
}

function Get-ContextPath {
    if ($DataRoot) {
        $root = $PSCmdlet.GetUnresolvedProviderPathFromPSPath($DataRoot)
        return (Join-Path (Join-Path $root 'runtime') 'reminder-context.json')
    }
    $scriptDir = Split-Path -Parent $PSCommandPath
    return (Join-Path $scriptDir 'reminder-context.json')
}

function Get-ReminderContext {
    $path = Get-ContextPath
    if (Test-Path -LiteralPath $path) {
        try {
            return (Get-Content -LiteralPath $path -Raw -Encoding UTF8 | ConvertFrom-Json)
        }
        catch {
            return $null
        }
    }
    return $null
}

function Resolve-SkillDirectory {
    if ($SkillDir) {
        return $PSCmdlet.GetUnresolvedProviderPathFromPSPath($SkillDir)
    }
    $ctx = Get-ReminderContext
    if ($ctx -and $ctx.skill_dir) { return [string]$ctx.skill_dir }
    $scriptDir = Split-Path -Parent $PSCommandPath
    $parent = Split-Path -Parent $scriptDir
    $skillMd = Join-Path $parent 'SKILL.md'
    # 仅当脚本仍在 po-wan-juan\scripts\ 下时才推断；runtime 副本不把数据目录误当成 Skill 目录。
    if ((Test-Path -LiteralPath $skillMd) -and ((Split-Path -Leaf $scriptDir) -eq 'scripts')) {
        return $parent
    }
    return $null
}

function Get-TemplateText {
    $candidates = @()
    $resolvedSkill = Resolve-SkillDirectory
    if ($resolvedSkill) {
        $candidates += (Join-Path (Join-Path $resolvedSkill 'references') 'daily-run-prompt.md')
    }
    $scriptDir = Split-Path -Parent $PSCommandPath
    $candidates += (Join-Path (Split-Path -Parent $scriptDir) 'references\daily-run-prompt.md')
    $candidates += (Join-Path $scriptDir 'daily-run-prompt.md')
    if ($DataRoot) {
        $root = $PSCmdlet.GetUnresolvedProviderPathFromPSPath($DataRoot)
        $candidates += (Join-Path (Join-Path $root 'runtime') 'daily-run-prompt.md')
    }
    foreach ($path in $candidates) {
        if ($path -and (Test-Path -LiteralPath $path)) {
            return (Get-Content -LiteralPath $path -Raw -Encoding UTF8)
        }
    }
    throw '找不到每日执行卡模板 references/daily-run-prompt.md。请升级到破万卷 v1.2.0。'
}

function Find-TodayWeChatZip([string]$day) {
    $stamp = [datetime]::ParseExact($day, 'yyyy-MM-dd', [Globalization.CultureInfo]::InvariantCulture).ToString('yyyyMMdd')
    $bases = @()
    if ($env:LOCALAPPDATA) { $bases += $env:LOCALAPPDATA }
    if ($env:USERPROFILE) { $bases += (Join-Path $env:USERPROFILE 'AppData\Local') }
    $hits = @()
    foreach ($base in ($bases | Select-Object -Unique)) {
        $pattern = Join-Path $base "WeChatBridge\Inbox\Ready\*\files\聊天记录_$stamp*.zip"
        $hits += @(Get-ChildItem -Path $pattern -ErrorAction SilentlyContinue)
    }
    if (-not $hits -or $hits.Count -eq 0) { return $null }
    # v1.5.0：只选「自己发给自己」的导出；和别人的聊天（不止一个顶层发送者）绝不自动选进来。
    $own = @($hits | Where-Object { Test-SelfChatZip $_.FullName })
    if ($own.Count -eq 0) { return $null }
    return ($own | Sort-Object LastWriteTime -Descending | Select-Object -First 1).FullName
}

function Test-SelfChatZip([string]$path) {
    try {
        Add-Type -AssemblyName System.IO.Compression.FileSystem -ErrorAction SilentlyContinue
        $zip = [System.IO.Compression.ZipFile]::OpenRead($path)
        try {
            $senders = @{}
            foreach ($entry in $zip.Entries) {
                if ($entry.FullName -notmatch '\.(txt|md)$') { continue }
                $reader = New-Object System.IO.StreamReader($entry.Open(), [System.Text.Encoding]::UTF8)
                try { $lines = $reader.ReadToEnd() -split "`r?`n" } finally { $reader.Dispose() }
                for ($i = 0; $i -lt $lines.Count - 1; $i++) {
                    $line = $lines[$i]
                    if ($line -match '^\*\*(.+?)\*\*\s*·') { $senders[$Matches[1]] = 1; continue }
                    if ($line -match '^·(\S.*?)\s*$') {
                        $name = $Matches[1]
                        if ($lines[$i + 1].Trim() -match '^\d{4}年\d{1,2}月\d{1,2}日\s+\d{1,2}:\d{2}') { $senders[$name] = 1 }
                    }
                }
            }
            return ($senders.Count -le 1)
        }
        finally { $zip.Dispose() }
    }
    catch { return $false }
}

function Should-AutoFindZip {
    if ($NoAutoZip) { return $false }
    if ($Zip) { return $false }
    if ($AutoZip) { return $true }
    if ($ShowReminder) { return $true }
    if ($DataRoot -and -not $PrintPrompt) { return $true }
    # -PrintPrompt 且给了 -DataRoot 时也自动填 zip，方便本机生成可粘贴执行卡。
    if ($DataRoot) { return $true }
    return $false
}

function Test-SundayDate([string]$day) {
    try {
        $d = [datetime]::ParseExact($day, 'yyyy-MM-dd', [Globalization.CultureInfo]::InvariantCulture)
        return ($d.DayOfWeek -eq [DayOfWeek]::Sunday)
    }
    catch { return $false }
}

function Find-PythonCommand {
    foreach ($name in 'python', 'python3', 'py') {
        $cmd = Get-Command $name -ErrorAction SilentlyContinue
        if ($cmd) { return $cmd.Source }
    }
    return $null
}

function Find-WeeklySummaryScript {
    $candidates = @()
    $resolvedSkill = Resolve-SkillDirectory
    if ($resolvedSkill) { $candidates += (Join-Path (Join-Path $resolvedSkill 'scripts') 'weekly_summary.py') }
    $scriptDir = Split-Path -Parent $PSCommandPath
    $candidates += (Join-Path $scriptDir 'weekly_summary.py')
    $candidates += (Join-Path $scriptDir 'scripts\weekly_summary.py')
    foreach ($path in $candidates) {
        if ($path -and (Test-Path -LiteralPath $path)) { return $path }
    }
    return $null
}

function Get-SundayWeeklyBlock {
    # v2.2.0：周日先扫描本机已有的三记好（三激好），再在同一张执行卡里合并索取聊天记录与缺失日期的三记好。
    # 扫描只返回日期，不返回三记好正文。
    $day = Get-TodayDateString
    if (-not (Test-SundayDate $day)) { return '' }
    $python = Find-PythonCommand
    $script = Find-WeeklySummaryScript
    if ($python -and $script) {
        try {
            $argsList = @($script, 'scan', '--card', '--date', $day)
            if ($DataRoot) { $argsList += @('--root', $PSCmdlet.GetUnresolvedProviderPathFromPSPath($DataRoot)) }
            # 计划任务可能没有控制台句柄；编码设置失败不能阻止扫描本机三记好。
            $prev = $null
            try { $prev = [Console]::OutputEncoding } catch { }
            try { [Console]::OutputEncoding = New-Object -TypeName System.Text.UTF8Encoding -ArgumentList $false } catch { }
            $env:PYTHONIOENCODING = 'utf-8'
            try { $out = & $python @argsList 2>$null } finally {
                if ($null -ne $prev) {
                    try { [Console]::OutputEncoding = $prev } catch { }
                }
            }
            if ($LASTEXITCODE -eq 0 -and $out) { return (($out -join [Environment]::NewLine).TrimEnd() + [Environment]::NewLine) }
        }
        catch { }
    }
    $d = [datetime]::ParseExact($day, 'yyyy-MM-dd', [Globalization.CultureInfo]::InvariantCulture)
    $sat = $d.AddDays(-1)
    return ([Environment]::NewLine + '周日周总结：今天是周日。' + [Environment]::NewLine +
        ('1. 聊天记录：请附上 {0}月{1}日（周六）22:00 后到今天 22:00 前的微信聊天记录导出 zip。' -f $sat.Month, $sat.Day) + [Environment]::NewLine +
        '2. 本周三记好（三激好）：请提供这一周每天记录的三记好；已经给过或本机已留档的不用重复提供（每天记 1 件也算）。' + [Environment]::NewLine +
        '3. 今天的日报 finish-daily 交付后不要结束，继续按 SKILL.md「每周亲读 / 周日周总结」写当周周总结：约 1000 字本周认知变化，加「本周三记好」按日期收录，再推荐一篇带原始链接的文章亲自读。' + [Environment]::NewLine)
}

function Get-DailyRunCard {
    $template = Get-TemplateText
    $day = Get-TodayDateString
    $resolvedSkill = Resolve-SkillDirectory
    $skillValue = $PlaceholderSkill
    # PrintPrompt 未给 -SkillDir / -DataRoot 时保持占位符，避免把本机路径写进通用提示词。
    if ($resolvedSkill -and ($SkillDir -or $DataRoot -or $ShowReminder)) {
        $skillValue = $resolvedSkill
    }
    $rootValue = $PlaceholderRoot
    if ($DataRoot) {
        $rootValue = $PSCmdlet.GetUnresolvedProviderPathFromPSPath($DataRoot)
    }
    # v1.5.2：执行卡不放 zip 路径（他先把 zip 路径单独发给 Agent，再粘贴执行卡）；
    # -Zip / -AutoZip 只为兼容旧调用保留，不再写进执行卡。
    # v1.7.1：执行卡标题版本从 $ScriptVersion 渲染，发版时不会再停在旧版。
    $card = $template.Replace('{{SKILL_DIR}}', $skillValue).Replace('{{DATA_ROOT}}', $rootValue).Replace('{{DATE}}', $day).Replace('{{VERSION}}', $ScriptVersion)
    $sunday = Get-SundayWeeklyBlock
    if ($sunday) { return ($card.TrimEnd() + "`n" + $sunday) }
    return ($card.TrimEnd() + "`n")
}

function Test-EdgeDebugPort([int]$p) {
    # run-daily 前探测主 Edge 调试端口（方案B）：只连本机，绝不触碰浏览器进程。
    try {
        $r = Invoke-RestMethod -Uri "http://127.0.0.1:$p/json/version" -TimeoutSec 3
        return $true
    }
    catch {
        return $false
    }
}

function Get-ReminderPrefix([bool]$portAvailable) {
    $prefix = "点确定后，把下面这份完整执行卡复制到剪贴板。先把今天微信导出 zip 的完整路径发给 Agent，再粘贴这份执行卡（即使是没有前后文的新对话）。想让 Agent 解析视频，就在消息里说「解析视频」。没有新内容可点取消。"
    if (Test-SundayDate (Get-TodayDateString)) {
        $prefix += "`n`n【周日】今天还要做本周周总结：请一并附上周六 22:00 后到今天 22:00 前的微信聊天记录，以及本周每天的三记好（三激好）；执行卡里已列出本机已有的日期，已有的不用重复提供。"
    }
    if (-not $portAvailable) {
        $prefix += "`n`n【B站字幕降级】今天 B站 CC 因 Edge 未开调试端口而降级（AI字幕→本地ASR→无字幕）。开启方法：先在 edge://settings/system 关掉「启动增强」和「关闭 Edge 后继续运行后台扩展和应用」，再双击 po-wan-juan\scripts\edge-debug-helper.cmd 并输入 Y（会重启 Edge，标签可恢复）；其余流程照常。"
    }
    return $prefix
}

function Get-ReminderMessage([bool]$portAvailable) {
    $prefix = Get-ReminderPrefix $portAvailable
    $card = (Get-DailyRunCard).TrimEnd()
    return $prefix + "`n`n" + $card + "`n"
}

function Show-NativeReminder {
    Add-Type -AssemblyName System.Windows.Forms
    Add-Type -AssemblyName System.Drawing
    [System.Windows.Forms.Application]::EnableVisualStyles()
    $portAvailable = Test-EdgeDebugPort $Port
    $card = (Get-DailyRunCard).TrimEnd()
    $prefix = Get-ReminderPrefix $portAvailable

    $form = New-Object System.Windows.Forms.Form
    $form.Text = '破万卷 · 今日投喂'
    $form.Width = 780
    $form.Height = 720
    $form.StartPosition = 'CenterScreen'
    $form.MinimumSize = New-Object System.Drawing.Size(560, 480)
    $form.TopMost = $true
    $form.Font = New-Object System.Drawing.Font('Microsoft YaHei UI', 9)

    $layout = New-Object System.Windows.Forms.TableLayoutPanel
    $layout.Dock = 'Fill'
    $layout.RowCount = 3
    $layout.ColumnCount = 1
    $layout.RowStyles.Add((New-Object System.Windows.Forms.RowStyle([System.Windows.Forms.SizeType]::AutoSize))) | Out-Null
    $layout.RowStyles.Add((New-Object System.Windows.Forms.RowStyle([System.Windows.Forms.SizeType]::Percent, 100))) | Out-Null
    $layout.RowStyles.Add((New-Object System.Windows.Forms.RowStyle([System.Windows.Forms.SizeType]::AutoSize))) | Out-Null

    $label = New-Object System.Windows.Forms.Label
    $label.AutoSize = $true
    $label.MaximumSize = New-Object System.Drawing.Size(740, 0)
    $label.Padding = New-Object System.Windows.Forms.Padding(12, 10, 12, 8)
    $label.Text = $prefix

    $box = New-Object System.Windows.Forms.TextBox
    $box.Multiline = $true
    $box.ReadOnly = $true
    $box.ScrollBars = 'Both'
    $box.WordWrap = $true
    $box.Dock = 'Fill'
    $box.Font = New-Object System.Drawing.Font('Consolas', 9)
    $box.Text = $card
    $box.HideSelection = $false
    $box.Margin = New-Object System.Windows.Forms.Padding(12, 0, 12, 0)

    $panel = New-Object System.Windows.Forms.FlowLayoutPanel
    $panel.Dock = 'Fill'
    $panel.FlowDirection = 'RightToLeft'
    $panel.Padding = New-Object System.Windows.Forms.Padding(8, 8, 8, 8)
    $panel.AutoSize = $true
    $panel.WrapContents = $false

    $ok = New-Object System.Windows.Forms.Button
    $ok.Text = '确定（复制执行卡）'
    $ok.AutoSize = $true
    $ok.DialogResult = [System.Windows.Forms.DialogResult]::OK
    $cancel = New-Object System.Windows.Forms.Button
    $cancel.Text = '取消'
    $cancel.AutoSize = $true
    $cancel.DialogResult = [System.Windows.Forms.DialogResult]::Cancel
    $panel.Controls.Add($ok)
    $panel.Controls.Add($cancel)

    $layout.Controls.Add($label, 0, 0)
    $layout.Controls.Add($box, 0, 1)
    $layout.Controls.Add($panel, 0, 2)
    $form.Controls.Add($layout)
    $form.AcceptButton = $ok
    $form.CancelButton = $cancel

    $choice = $form.ShowDialog()
    if ($choice -eq [System.Windows.Forms.DialogResult]::OK) {
        try {
            [System.Windows.Forms.Clipboard]::SetText($card)
        }
        catch {
            # 剪贴板失败也不再弹第二窗：执行卡已显示在窗口里，可手动复制。
        }
    }
}

# ---- v1.5.2：提醒弹窗单实例。新弹窗启动时只关掉上一个还开着的破万卷提醒弹窗（按 PID 文件），不带 /T，不碰别的进程。----
function Get-RuntimeDirectory {
    if ($DataRoot) {
        return (Join-Path ($PSCmdlet.GetUnresolvedProviderPathFromPSPath($DataRoot)) 'runtime')
    }
    $scriptDir = Split-Path -Parent $PSCommandPath
    if ((Split-Path -Leaf $scriptDir) -eq 'runtime') { return $scriptDir }
    $ctx = Get-ReminderContext
    if ($ctx -and $ctx.data_root) { return (Join-Path ([string]$ctx.data_root) 'runtime') }
    return $null
}

function Test-ReminderProcess([int]$ProcessId) {
    # 只认「powershell 在跑 daily-reminder.ps1 / windows-reminder.ps1 的 -ShowReminder」这一种进程，PID 被复用也不误杀。
    try {
        $proc = Get-CimInstance Win32_Process -Filter "ProcessId=$ProcessId" -ErrorAction Stop
    }
    catch { return $false }
    if (-not $proc) { return $false }
    $name = [string]$proc.Name
    $cmd = [string]$proc.CommandLine
    return (($name -ieq 'powershell.exe') -or ($name -ieq 'pwsh.exe')) -and
           ($cmd -match '(?i)(daily|windows)-reminder\.ps1') -and ($cmd -match '(?i)-ShowReminder')
}

function Close-OlderReminderPopups([string]$RuntimeDir) {
    $closed = @()
    if (-not $RuntimeDir) { return $closed }
    $pidFile = Join-Path $RuntimeDir 'reminder-popup.pid'
    if (Test-Path -LiteralPath $pidFile) {
        $raw = (Get-Content -LiteralPath $pidFile -Raw -ErrorAction SilentlyContinue)
        $oldPid = 0
        if ($raw -and [int]::TryParse($raw.Trim(), [ref]$oldPid) -and $oldPid -gt 0 -and $oldPid -ne $PID) {
            if (Test-ReminderProcess $oldPid) {
                try {
                    Stop-Process -Id $oldPid -Force -ErrorAction Stop   # 只结束这一个 PID，不用 -T / 进程树
                    $closed += $oldPid
                }
                catch { }
            }
        }
    }
    # 兜底：PID 文件丢失或被覆盖时，找命令行明确是提醒弹窗的其他 powershell 进程（同样只结束该 PID）。
    $currentSession = (Get-Process -Id $PID).SessionId
    try {
        Get-CimInstance Win32_Process -Filter "(Name='powershell.exe' OR Name='pwsh.exe') AND SessionId=$currentSession" -ErrorAction Stop |
            Where-Object { $_.ProcessId -ne $PID -and ($closed -notcontains [int]$_.ProcessId) } |
            ForEach-Object {
                $cmd = [string]$_.CommandLine
                if (($cmd -match '(?i)(daily|windows)-reminder\.ps1') -and ($cmd -match '(?i)-ShowReminder')) {
                    try { Stop-Process -Id $_.ProcessId -Force -ErrorAction Stop; $closed += [int]$_.ProcessId } catch { }
                }
            }
    }
    catch { }
    try {
        New-Item -ItemType Directory -Path $RuntimeDir -Force | Out-Null
        Set-Content -LiteralPath $pidFile -Value ([string]$PID) -Encoding ASCII
    }
    catch { }
    return $closed
}

function Clear-ReminderPidFile([string]$RuntimeDir) {
    if (-not $RuntimeDir) { return }
    $pidFile = Join-Path $RuntimeDir 'reminder-popup.pid'
    if (Test-Path -LiteralPath $pidFile) {
        $raw = (Get-Content -LiteralPath $pidFile -Raw -ErrorAction SilentlyContinue)
        if ($raw -and $raw.Trim() -eq [string]$PID) { Remove-Item -LiteralPath $pidFile -Force -ErrorAction SilentlyContinue }
    }
}

if ($CloseOlderOnly) {
    # 只做单实例清理并报告关掉了哪些旧弹窗 PID：不弹窗、不建任务，供测试与排障。
    [Console]::OutputEncoding = New-Object -TypeName System.Text.UTF8Encoding -ArgumentList $false
    $closed = Close-OlderReminderPopups (Get-RuntimeDirectory)
    Clear-ReminderPidFile (Get-RuntimeDirectory)
    Write-Output (@{ closed = @($closed); pid = $PID } | ConvertTo-Json -Compress)
    exit 0
}

if ($PrintPrompt) {
    # 只打印完整执行卡：不弹窗、不创建计划任务，也不创建任何目录。
    [Console]::OutputEncoding = New-Object -TypeName System.Text.UTF8Encoding -ArgumentList $false
    Write-Output (Get-DailyRunCard).TrimEnd()
    exit 0
}

if ($PortCheckOnly) {
    # 只探测端口并输出 JSON：不弹窗、不创建任何目录，供 run-daily 前检测与测试使用。
    [Console]::OutputEncoding = New-Object -TypeName System.Text.UTF8Encoding -ArgumentList $false
    $available = Test-EdgeDebugPort $Port
    Write-Output (@{ port = $Port; available = $available } | ConvertTo-Json -Compress)
    exit 0
}

if ($PrintMessage) {
    # 只打印提醒文案（含端口降级提示与完整执行卡）：不弹窗、不创建计划任务，供测试与排障。
    [Console]::OutputEncoding = New-Object -TypeName System.Text.UTF8Encoding -ArgumentList $false
    $available = Test-EdgeDebugPort $Port
    Write-Output (Get-ReminderMessage $available)
    exit 0
}

if ($ShowReminder) {
    $reminderRuntime = Get-RuntimeDirectory
    $reminderMutex = $null
    $ownsMutex = $false
    try {
        $reminderMutex = New-Object System.Threading.Mutex($false, 'Local\PoWanJuanReminderPopup')
        $ownsMutex = $reminderMutex.WaitOne(15000)
    }
    catch [System.Threading.AbandonedMutexException] { $ownsMutex = $true }
    catch { }
    try {
        $null = Close-OlderReminderPopups $reminderRuntime
    }
    finally {
        if ($ownsMutex -and $reminderMutex) { $reminderMutex.ReleaseMutex() }
    }
    try {
        Show-NativeReminder
    }
    finally {
        Clear-ReminderPidFile $reminderRuntime
    }
    exit 0
}

if ($Uninstall) {
    if ($PSCmdlet.ShouldProcess($TaskName, '移除每日投喂提醒，不删除个人数据')) {
        $existing = Get-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue
        if ($existing) {
            $existing | Unregister-ScheduledTask -Confirm:$false
            Write-Output "已移除任务：$TaskName。个人数据未删除。"
        }
        else {
            Write-Output "任务不存在：$TaskName。个人数据未删除。"
        }
    }
    exit 0
}

if (-not $DataRoot) {
    throw '请通过 -DataRoot 指定破万卷个人数据目录。'
}
if (-not $IsWindows -and $PSVersionTable.PSEdition -eq 'Core') {
    throw 'Windows 原生提醒只能在 Windows 上安装。'
}

$resolvedRoot = $PSCmdlet.GetUnresolvedProviderPathFromPSPath($DataRoot)
$runtimeDir = Join-Path $resolvedRoot 'runtime'
$runtimeScript = Join-Path $runtimeDir 'daily-reminder.ps1'
$runtimeTemplate = Join-Path $runtimeDir 'daily-run-prompt.md'
$runtimeContext = Join-Path $runtimeDir 'reminder-context.json'
$engine = Join-Path $env:SystemRoot 'System32\WindowsPowerShell\v1.0\powershell.exe'
$actionArguments = '-NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File "{0}" -ShowReminder -DataRoot "{1}"' -f $runtimeScript, $resolvedRoot
$at = [datetime]::ParseExact($Time, 'HH:mm', [Globalization.CultureInfo]::InvariantCulture)

if ($PSCmdlet.ShouldProcess($TaskName, "创建或更新每天 $Time 的当前用户提醒")) {
    New-Item -ItemType Directory -Path $runtimeDir -Force | Out-Null
    Copy-Item -LiteralPath $PSCommandPath -Destination $runtimeScript -Force

    $templateSource = $null
    $installSkill = Resolve-SkillDirectory
    if ($installSkill) {
        $candidate = Join-Path (Join-Path $installSkill 'references') 'daily-run-prompt.md'
        if (Test-Path -LiteralPath $candidate) { $templateSource = $candidate }
    }
    if (-not $templateSource) {
        $sibling = Join-Path (Split-Path -Parent (Split-Path -Parent $PSCommandPath)) 'references\daily-run-prompt.md'
        if (Test-Path -LiteralPath $sibling) { $templateSource = $sibling }
    }
    if ($templateSource) {
        Copy-Item -LiteralPath $templateSource -Destination $runtimeTemplate -Force
    }
    # v2.2.0：runtime 副本旁放一份 weekly_summary.py，周日扫描本机三记好时不依赖 Skill 目录。
    $weeklySource = $null
    if ($installSkill) {
        $candidate = Join-Path (Join-Path $installSkill 'scripts') 'weekly_summary.py'
        if (Test-Path -LiteralPath $candidate) { $weeklySource = $candidate }
    }
    if (-not $weeklySource) {
        $sibling = Join-Path (Split-Path -Parent $PSCommandPath) 'weekly_summary.py'
        if ((Test-Path -LiteralPath $sibling) -and ((Resolve-Path -LiteralPath $sibling).Path -ne (Join-Path $runtimeDir 'weekly_summary.py'))) { $weeklySource = $sibling }
    }
    if ($weeklySource) {
        Copy-Item -LiteralPath $weeklySource -Destination (Join-Path $runtimeDir 'weekly_summary.py') -Force
    }

    $context = @{
        version   = $ScriptVersion
        skill_dir = $installSkill
        data_root = $resolvedRoot
    }
    $context | ConvertTo-Json | Set-Content -LiteralPath $runtimeContext -Encoding UTF8

    $action = New-ScheduledTaskAction -Execute $engine -Argument $actionArguments
    $trigger = New-ScheduledTaskTrigger -Daily -At $at
    $settings = New-ScheduledTaskSettingsSet -StartWhenAvailable -MultipleInstances IgnoreNew -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries
    $principal = New-ScheduledTaskPrincipal -UserId ([System.Security.Principal.WindowsIdentity]::GetCurrent().Name) -LogonType Interactive -RunLevel Limited

    Register-ScheduledTask -TaskName $TaskName -Action $action -Trigger $trigger -Settings $settings -Principal $principal -Description '破万卷：每天提醒用户把今日微信聊天记录交给 Agent。' -Force | Out-Null
    Write-Output "已创建或更新任务：$TaskName"
    Write-Output "执行时间：每天 $Time（当前用户登录时）"
    Write-Output "提醒脚本：$runtimeScript"
    Write-Output '卸载：使用同一脚本并添加 -Uninstall；不会删除个人数据。'
}
