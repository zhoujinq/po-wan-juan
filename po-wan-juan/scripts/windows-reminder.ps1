# 破万卷 v1.0.0 · 每日 22:00 投喂提醒（当前用户，无需管理员）
# 安装/更新会把本脚本复制到数据目录 runtime\daily-reminder.ps1，计划任务指向该副本。
[CmdletBinding(SupportsShouldProcess = $true, ConfirmImpact = 'Low')]
param(
    [string]$DataRoot,
    [ValidatePattern('^([01]\d|2[0-3]):[0-5]\d$')]
    [string]$Time = '22:00',
    [int]$Port = 9222,
    [switch]$ShowReminder,
    [switch]$PrintPrompt,
    [switch]$PrintMessage,
    [switch]$PortCheckOnly,
    [switch]$Uninstall,
    [switch]$Version
)

$ErrorActionPreference = 'Stop'
$TaskName = '破万卷-每日投喂提醒'
$ScriptVersion = '1.0.0'

if ($Version) {
    Write-Output "破万卷提醒脚本 v$ScriptVersion"
    exit 0
}

function Get-FeedPrompt {
    # 每日投喂提示词：一行话＋当天 zip。存放目录由使用者在对话里选定，内部流水线由 Skill 负责，提示词不写死任何本机路径。
    return @"
破万卷：这是今天的聊天记录
（请附上今天的微信聊天导出 zip；没有新内容可以直接略过。）
"@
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

function Get-ReminderMessage([bool]$portAvailable) {
    $message = "今晚的记录，不必都由你读。`n`n请把今天的微信聊天导出 zip 交给你的 Agent，并说一句：破万卷：这是今天的聊天记录。也可以直接把 zip 的路径贴给 Agent。`n点击确定后会复制这句投喂提示词；没有新内容时可以直接略过。"
    if (-not $portAvailable) {
        $message += "`n`n【B站字幕降级】今天 B站 CC 因 Edge 未开调试端口而降级（AI字幕→本地ASR→无字幕）。开启方法：先在 edge://settings/system 关掉「启动增强」和「关闭 Edge 后继续运行后台扩展和应用」，再双击 po-wan-juan\scripts\edge-debug-helper.cmd 并输入 Y（会重启 Edge，标签可恢复）；其余流程照常。"
    }
    return $message
}

function Show-NativeReminder {
    Add-Type -AssemblyName System.Windows.Forms
    $prompt = Get-FeedPrompt
    $portAvailable = Test-EdgeDebugPort $Port
    $message = Get-ReminderMessage $portAvailable
    $choice = [System.Windows.Forms.MessageBox]::Show(
        $message,
        '破万卷 · 今日投喂',
        [System.Windows.Forms.MessageBoxButtons]::OKCancel,
        [System.Windows.Forms.MessageBoxIcon]::Information
    )
    if ($choice -eq [System.Windows.Forms.DialogResult]::OK) {
        try {
            [System.Windows.Forms.Clipboard]::SetText($prompt)
            [void][System.Windows.Forms.MessageBox]::Show(
                '投喂提示词已复制。请打开 Agent，粘贴这句话并附上今天的 zip。',
                '破万卷',
                [System.Windows.Forms.MessageBoxButtons]::OK,
                [System.Windows.Forms.MessageBoxIcon]::Information
            )
        }
        catch {
            [void][System.Windows.Forms.MessageBox]::Show(
                "剪贴板暂时不可用。请直接告诉 Agent：破万卷：这是今天的聊天记录（并附上今天的 zip）。",
                '破万卷 · 请手动投喂',
                [System.Windows.Forms.MessageBoxButtons]::OK,
                [System.Windows.Forms.MessageBoxIcon]::Warning
            )
        }
    }
}

if ($PrintPrompt) {
    # 只打印投喂提示词：不弹窗、不创建计划任务，也不创建任何目录；提示词不含本机路径。
    [Console]::OutputEncoding = New-Object -TypeName System.Text.UTF8Encoding -ArgumentList $false
    Write-Output (Get-FeedPrompt)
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
    # 只打印提醒文案（含端口降级提示）：不弹窗、不创建计划任务，供测试与排障。
    [Console]::OutputEncoding = New-Object -TypeName System.Text.UTF8Encoding -ArgumentList $false
    $available = Test-EdgeDebugPort $Port
    Write-Output (Get-ReminderMessage $available)
    exit 0
}

if ($ShowReminder) {
    Show-NativeReminder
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
            Write-Output "任务不存在：$TaskName。个人数据未改动。"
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
$engine = Join-Path $env:SystemRoot 'System32\WindowsPowerShell\v1.0\powershell.exe'
$actionArguments = '-NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File "{0}" -ShowReminder -DataRoot "{1}"' -f $runtimeScript, $resolvedRoot
$at = [datetime]::ParseExact($Time, 'HH:mm', [Globalization.CultureInfo]::InvariantCulture)

if ($PSCmdlet.ShouldProcess($TaskName, "创建或更新每天 $Time 的当前用户提醒")) {
    New-Item -ItemType Directory -Path $runtimeDir -Force | Out-Null
    Copy-Item -LiteralPath $PSCommandPath -Destination $runtimeScript -Force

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
