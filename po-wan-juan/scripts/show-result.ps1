# 破万卷 v1.2.0 · 每日结果摘要弹窗（第5轮 t53u；v1.2.0 增 -FailPath 失败窗）
# 读 powanjuan.py daily-summary 写出的 state/summary-<date>.json：
#   标题「破万卷·今日结果」；正文＝耗时/分析范围/新增消息与四类计数/去重跳过/日报路径。
#   点「确定」用默认程序打开完整日报（Start-Process）；「取消」不打开。
#   正文不放日报摘要正文，只放统计＋路径（避免弹窗过长）。
# -PrintMessage 只打印文案不弹窗（供测试与排障）；-NoOpen 弹窗但确定后不打开日报。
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
    [void][System.Windows.Forms.MessageBox]::Show(
        $FailMessage,
        $FailTitle,
        [System.Windows.Forms.MessageBoxButtons]::OK,
        [System.Windows.Forms.MessageBoxIcon]::Warning
    )
    exit 0
}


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

function Get-ResultMessage($summary) {
    $lines = @()
    $elapsed = $summary.elapsed_pipeline_seconds
    $agent = $summary.agent_seconds
    if ($null -ne $elapsed -and $null -ne $agent) {
        $lines += "本次耗时：脚本 $elapsed 秒；端到端 $(Format-Duration ([double]$agent))"
    }
    elseif ($null -ne $elapsed) {
        $lines += "本次耗时：脚本 $elapsed 秒"
    }
    elseif ($null -ne $agent) {
        $lines += "本次耗时：端到端 $(Format-Duration ([double]$agent))"
    }
    else {
        $lines += '本次耗时：未记录'
    }
    if ($summary.range_start -and $summary.range_end) {
        $lines += "分析时间范围：$($summary.range_start) 至 $($summary.range_end)"
    }
    else {
        $lines += '分析时间范围：本次无新增消息（全部重复或无时间范围）'
    }
    $lines += "共 $($summary.messages_new) 条消息（新增）：文章 $($summary.articles) 篇、图文 $($summary.image_text) 条、视频 $($summary.videos) 个、随笔 $($summary.notes) 条、贴图 $($summary.images) 张"
    $lines += "去重跳过 $($summary.messages_dup) 条"
    if ($summary.body_status -eq 'placeholder') { $lines += '正文待 Agent 撰写' }
    if ($summary.daily_path) { $lines += "日报：$($summary.daily_path)" }
    $lines += ''
    $lines += '点确定打开完整日报（取消则不打开）。'
    return ($lines -join "`n")
}

$path = Resolve-SummaryPath
if (-not (Test-Path -LiteralPath $path)) {
    throw "结果摘要不存在：$path（请先运行 powanjuan.py daily-summary）"
}
$summary = Get-Content -LiteralPath $path -Raw -Encoding UTF8 | ConvertFrom-Json
$message = Get-ResultMessage $summary

if ($PrintMessage) {
    # 只打印文案：不弹窗、不打开日报、不创建任何目录，供测试与排障。
    [Console]::OutputEncoding = New-Object -TypeName System.Text.UTF8Encoding -ArgumentList $false
    Write-Output $message
    exit 0
}

Add-Type -AssemblyName System.Windows.Forms
$choice = [System.Windows.Forms.MessageBox]::Show(
    $message,
    '破万卷·今日结果',
    [System.Windows.Forms.MessageBoxButtons]::OKCancel,
    [System.Windows.Forms.MessageBoxIcon]::Information
)
if ($choice -eq [System.Windows.Forms.DialogResult]::OK -and -not $NoOpen) {
    if ($summary.daily_path -and (Test-Path -LiteralPath $summary.daily_path)) {
        Start-Process -FilePath $summary.daily_path
    }
    else {
        [void][System.Windows.Forms.MessageBox]::Show(
            "日报文件不存在：$($summary.daily_path)",
            '破万卷·今日结果',
            [System.Windows.Forms.MessageBoxButtons]::OK,
            [System.Windows.Forms.MessageBoxIcon]::Warning
        )
    }
}
exit 0