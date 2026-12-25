# 破万卷 v2.1.2 · 每日结果摘要弹窗
# 读 powanjuan.py daily-summary 写出的 state/summary-<date>.json：
#   标题「破万卷·今日结果」；v1.7 正文严格分行：第 1 行端到端耗时；第 2 行分析资料总量与分项；其余每项一行。
#   窗口文本用 CRLF 换行（WinForms TextBox 只认 \r\n，单独 \n 会挤成一行）。
#   自绘 WinForms 模态窗（ShowDialog），不自动关闭、不设倒计时；进程可由 finish-daily 后台拉起。
#   三个选项：
#     1. 查看今日日报（默认）——用默认程序打开日报 md
#     2. 打开所在文件夹并复制路径——Explorer /select，并把人类入口路径写入剪贴板
#     3. 今天先不看——只关窗，不是从此关闭结果弹窗
#   展示/复制路径优先用人类入口：<成果夹>\每日日报\YYYY-MM-DD.md（目录连接可用时），否则用 summary.daily_path。
# -PrintMessage 只打印文案不弹窗（供测试与排障）；-NoOpen 弹窗但「查看今日日报」不打开文件。
# 本脚本不创建计划任务、不触碰浏览器进程、不结束任何进程。
[CmdletBinding()]
param(
    [string]$SummaryPath,
    [string]$Root,
    [string]$Date,
    [switch]$NoOpen,
    [switch]$PrintMessage,
    [string]$FailPath,
    [string]$FailMessage
)

$ErrorActionPreference = 'Stop'
$FailTitle = '破万卷·今日结果（未通过）'

function Resolve-SummaryPath {
    if ($SummaryPath) { return $SummaryPath }
    if ($Root -and $Date) { return (Join-Path (Join-Path $Root 'state') "summary-$Date.json") }
    throw '请指定 -SummaryPath <summary.json>，或 -Root <数据目录> -Date YYYY-MM-DD。'
}

function Format-Duration([double]$seconds) {
    $total = [int][Math]::Round($seconds)
    $minutes = [int][Math]::Floor($total / 60)
    $rest = $total % 60
    if ($minutes -gt 0) { return "$minutes 分 $rest 秒" }
    return "$rest 秒"
}

function Resolve-DataRoot($summary, [string]$summaryFile) {
    if ($Root) { return $Root }
    if ($summary.data_root) { return [string]$summary.data_root }
    if ($summaryFile) {
        $stateDir = Split-Path -Parent $summaryFile
        if ((Split-Path -Leaf $stateDir) -eq 'state') {
            return (Split-Path -Parent $stateDir)
        }
    }
    if ($summary.daily_path) {
        $dailyDir = Split-Path -Parent ([string]$summary.daily_path)
        if ((Split-Path -Leaf $dailyDir) -eq 'daily') {
            return (Split-Path -Parent $dailyDir)
        }
    }
    return $null
}

function Resolve-DisplayDailyPath($summary, [string]$dataRoot) {
    $fallback = $null
    if ($summary.daily_path) { $fallback = [string]$summary.daily_path }
    $dayName = $null
    if ($summary.date) {
        $dayName = "$($summary.date).md"
    }
    elseif ($fallback) {
        $dayName = Split-Path -Leaf $fallback
    }
    elseif ($Date) {
        $dayName = "$Date.md"
    }
    if ($dataRoot -and $dayName) {
        $human = Join-Path (Join-Path (Split-Path -Parent $dataRoot) '每日日报') $dayName
        if (Test-Path -LiteralPath $human) { return $human }
        $underRoot = Join-Path (Join-Path $dataRoot 'daily') $dayName
        if (Test-Path -LiteralPath $underRoot) { return $underRoot }
    }
    if ($fallback) { return $fallback }
    return $null
}

function Get-ResultMessage($summary, [string]$displayPath) {
    $lines = @()
    $agent = if ($null -ne $summary.agent_seconds) { $summary.agent_seconds } else { $summary.elapsed_seconds }
    if ($null -ne $agent) { $lines += "端到端耗时：$(Format-Duration ([double]$agent))" }
    else { $lines += '端到端耗时：未记录' }
    $lines += "分析资料 $($summary.messages_new) 条：文章 $($summary.articles) 篇｜图文 $($summary.image_text) 条｜视频 $($summary.videos) 个｜你给自己的随笔 $($summary.notes) 条｜贴图 $($summary.images) 张"
    if ($summary.range_start -and $summary.range_end) {
        $lines += "时间范围：$($summary.range_start) 至 $($summary.range_end)"
    }
    else {
        $lines += '时间范围：本次无新增消息（全部重复或无时间范围）'
    }
    $lines += "去重跳过 $($summary.messages_dup) 条"
    if ($null -ne $summary.unread) {
        $lines += "未读 $($summary.unread) 条"
        $lines += "只能在微信或 App 里看的 $($summary.manual) 条（链接在日报末尾）"
        $lines += "已看图 $($summary.images_viewed) 张"
    }
    if ($summary.body_status -eq 'placeholder') { $lines += '正文待 Agent 撰写' }
    if ($displayPath) { $lines += ("日报：" + $displayPath) }
    elseif ($summary.daily_path) { $lines += ("日报：" + [string]$summary.daily_path) }
    $lines += ''
    $lines += '请选择：查看今日日报（默认）／打开所在文件夹并复制路径／今天先不看'
    return ($lines -join "`n")
}

function ConvertTo-WindowText([string]$text) {
    # WinForms TextBox 只把 CRLF 当换行：统一成 `r`n，保证每项真的另起一行。
    return (($text -replace "`r`n", "`n") -replace "`n", "`r`n")
}

function Show-FailForm {
    param([string]$Message, [string]$Title)
    $form = New-Object System.Windows.Forms.Form
    $form.Text = $Title
    $form.StartPosition = 'CenterScreen'
    $form.FormBorderStyle = 'FixedDialog'
    $form.MaximizeBox = $false
    $form.MinimizeBox = $false
    $form.ShowInTaskbar = $true
    $form.TopMost = $true
    $form.AutoScaleMode = 'Font'
    $form.ClientSize = New-Object System.Drawing.Size(520, 360)

    $box = New-Object System.Windows.Forms.TextBox
    $box.Multiline = $true
    $box.ReadOnly = $true
    $box.ScrollBars = 'Vertical'
    $box.BorderStyle = 'None'
    $box.BackColor = $form.BackColor
    $box.Location = New-Object System.Drawing.Point(16, 16)
    $box.Size = New-Object System.Drawing.Size(488, 280)
    $box.Text = ConvertTo-WindowText $Message
    $form.Controls.Add($box)

    $ok = New-Object System.Windows.Forms.Button
    $ok.Text = '知道了'
    $ok.Size = New-Object System.Drawing.Size(100, 32)
    $ok.Location = New-Object System.Drawing.Point(404, 308)
    $ok.DialogResult = [System.Windows.Forms.DialogResult]::OK
    $form.AcceptButton = $ok
    $form.Controls.Add($ok)
    $form.Add_Shown({ $form.Activate(); $form.BringToFront() })
    [void]$form.ShowDialog()
    $form.Dispose()
}

function Show-ResultForm {
    param(
        [string]$Message,
        [string]$DailyPath,
        [switch]$SkipOpen
    )
    $form = New-Object System.Windows.Forms.Form
    $form.Text = '破万卷·今日结果'
    $form.StartPosition = 'CenterScreen'
    $form.FormBorderStyle = 'FixedDialog'
    $form.MaximizeBox = $false
    $form.MinimizeBox = $false
    $form.ShowInTaskbar = $true
    $form.TopMost = $true
    $form.AutoScaleMode = 'Font'
    $form.ClientSize = New-Object System.Drawing.Size(560, 400)
    # 不设自动关闭或倒计时；用户必须点按钮或关窗。

    $box = New-Object System.Windows.Forms.TextBox
    $box.Multiline = $true
    $box.ReadOnly = $true
    $box.ScrollBars = 'Vertical'
    $box.BorderStyle = 'None'
    $box.BackColor = $form.BackColor
    $box.Location = New-Object System.Drawing.Point(16, 16)
    $box.Size = New-Object System.Drawing.Size(528, 300)
    $box.Text = ConvertTo-WindowText $Message
    $form.Controls.Add($box)

    $btnView = New-Object System.Windows.Forms.Button
    $btnView.Text = '查看今日日报'
    $btnView.Size = New-Object System.Drawing.Size(140, 36)
    $btnView.Location = New-Object System.Drawing.Point(16, 340)
    $btnView.DialogResult = [System.Windows.Forms.DialogResult]::Yes
    $form.AcceptButton = $btnView
    $form.Controls.Add($btnView)

    $btnFolder = New-Object System.Windows.Forms.Button
    $btnFolder.Text = '打开所在文件夹并复制路径'
    $btnFolder.Size = New-Object System.Drawing.Size(220, 36)
    $btnFolder.Location = New-Object System.Drawing.Point(168, 340)
    $btnFolder.DialogResult = [System.Windows.Forms.DialogResult]::Retry
    $form.Controls.Add($btnFolder)

    $btnSkip = New-Object System.Windows.Forms.Button
    $btnSkip.Text = '今天先不看'
    $btnSkip.Size = New-Object System.Drawing.Size(140, 36)
    $btnSkip.Location = New-Object System.Drawing.Point(404, 340)
    $btnSkip.DialogResult = [System.Windows.Forms.DialogResult]::Cancel
    $form.CancelButton = $btnSkip
    $form.Controls.Add($btnSkip)

    $form.Add_Shown({ $form.Activate(); $form.BringToFront() })
    $choice = $form.ShowDialog()
    $form.Dispose()

    if ($choice -eq [System.Windows.Forms.DialogResult]::Yes) {
        if (-not $SkipOpen) {
            if ($DailyPath -and (Test-Path -LiteralPath $DailyPath)) {
                Start-Process -FilePath $DailyPath
            }
            else {
                [void][System.Windows.Forms.MessageBox]::Show(
                    "日报文件不存在：$DailyPath",
                    '破万卷·今日结果',
                    [System.Windows.Forms.MessageBoxButtons]::OK,
                    [System.Windows.Forms.MessageBoxIcon]::Warning
                )
            }
        }
    }
    elseif ($choice -eq [System.Windows.Forms.DialogResult]::Retry) {
        if ($DailyPath) {
            try {
                [System.Windows.Forms.Clipboard]::SetText($DailyPath)
            } catch {
                # 剪贴板偶发占用：仍继续打开文件夹
            }
            if (Test-Path -LiteralPath $DailyPath) {
                Start-Process -FilePath 'explorer.exe' -ArgumentList @('/select,', $DailyPath)
            }
            else {
                $dir = Split-Path -Parent $DailyPath
                if ($dir -and (Test-Path -LiteralPath $dir)) {
                    Start-Process -FilePath 'explorer.exe' -ArgumentList $dir
                }
                else {
                    [void][System.Windows.Forms.MessageBox]::Show(
                        "日报文件不存在：$DailyPath",
                        '破万卷·今日结果',
                        [System.Windows.Forms.MessageBoxButtons]::OK,
                        [System.Windows.Forms.MessageBoxIcon]::Warning
                    )
                }
            }
        }
    }
    # Cancel / 关闭窗口＝今天先不看：什么也不做
}

# ---- 失败窗 ----
if ($FailPath -or $FailMessage) {
    if ($FailPath) {
        if (-not (Test-Path -LiteralPath $FailPath)) { throw "失败提示文件不存在：$FailPath" }
        $FailMessage = Get-Content -LiteralPath $FailPath -Raw -Encoding UTF8
    }
    if ($PrintMessage) {
        [Console]::OutputEncoding = New-Object -TypeName System.Text.UTF8Encoding -ArgumentList $false
        Write-Output $FailMessage
        exit 0
    }
    Add-Type -AssemblyName System.Windows.Forms
    Add-Type -AssemblyName System.Drawing
    Show-FailForm -Message $FailMessage -Title $FailTitle
    exit 0
}

# ---- 成功结果窗 ----
$path = Resolve-SummaryPath
if (-not (Test-Path -LiteralPath $path)) {
    throw "结果摘要不存在：$path（请先运行 powanjuan.py daily-summary）"
}
$summary = Get-Content -LiteralPath $path -Raw -Encoding UTF8 | ConvertFrom-Json
$dataRoot = Resolve-DataRoot $summary $path
$displayPath = Resolve-DisplayDailyPath $summary $dataRoot
$message = Get-ResultMessage $summary $displayPath

if ($PrintMessage) {
    # 只打印文案：不弹窗、不打开日报、不创建任何目录，供测试与排障。
    [Console]::OutputEncoding = New-Object -TypeName System.Text.UTF8Encoding -ArgumentList $false
    Write-Output $message
    exit 0
}

Add-Type -AssemblyName System.Windows.Forms
Add-Type -AssemblyName System.Drawing
Show-ResultForm -Message $message -DailyPath $displayPath -SkipOpen:$NoOpen
exit 0
