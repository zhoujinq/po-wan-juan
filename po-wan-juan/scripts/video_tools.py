#!/usr/bin/env python3
"""破万卷 v1.5.1：本机视频工具链（只在使用者自己的电脑上跑，Grok 不解析视频）。

- ffmpeg：抽关键帧（给宿主/豆包看图）、把音频转成 16k 单声道 wav。
- yt-dlp：下载公开视频的音频/视频（不传 cookie、不改 UA、不解密任何浏览器数据）。
- SenseVoice-Small（sherpa-onnx int8 模型，本机 CPU）：没有字幕时转写音频。

找工具的顺序：config.video 里写的路径 → PATH → winget 用户级安装位置。
任何一步缺失都如实返回 unavailable，调用方据此标注，绝不假装读过。
"""

from __future__ import annotations

import glob
import importlib.util
import json
import os
import shutil
import subprocess
import sys
import wave
from pathlib import Path

ASR_CHUNK_SECONDS = 25  # SenseVoice 单段不宜过长：按 25 秒切段转写再拼接
MAX_MEDIA_SECONDS = 3 * 60 * 60
SENSEVOICE_GLOB = "sherpa-onnx-sense-voice-*"


def _local_appdata(environ=None) -> Path | None:
    env = os.environ if environ is None else environ
    value = env.get("LOCALAPPDATA")
    return Path(value) if value else None


def find_ffmpeg(config: dict | None = None, name: str = "ffmpeg", environ=None) -> str | None:
    video = (config or {}).get("video") or {}
    configured = video.get(name)
    if configured and Path(configured).is_file():
        return str(configured)
    found = shutil.which(name)
    if found:
        return found
    local = _local_appdata(environ)
    if local:
        link = local / "Microsoft" / "WinGet" / "Links" / f"{name}.exe"
        if link.is_file():
            return str(link)
        pattern = str(local / "Microsoft" / "WinGet" / "Packages" / "Gyan.FFmpeg*" / "*" / "bin" / f"{name}.exe")
        hits = sorted(glob.glob(pattern))
        if hits:
            return hits[-1]
    return None


def ytdlp_command(config: dict | None = None) -> list[str] | None:
    video = (config or {}).get("video") or {}
    configured = video.get("yt_dlp")
    if configured and Path(configured).is_file():
        return [str(configured)]
    found = shutil.which("yt-dlp")
    if found:
        return [found]
    if importlib.util.find_spec("yt_dlp") is not None:
        return [sys.executable, "-m", "yt_dlp"]
    return None


def find_asr_model(config: dict | None = None, environ=None) -> Path | None:
    video = (config or {}).get("video") or {}
    configured = video.get("asr_model_dir")
    candidates = [Path(configured)] if configured else []
    local = _local_appdata(environ)
    if local:
        candidates += sorted((local / "po-wan-juan" / "models").glob(SENSEVOICE_GLOB), reverse=True)
    for directory in candidates:
        if (directory / "tokens.txt").is_file() and list(directory.glob("model*.onnx")):
            return directory
    return None


def asr_available(config: dict | None = None) -> bool:
    return find_asr_model(config) is not None and importlib.util.find_spec("sherpa_onnx") is not None


def tool_status(config: dict | None = None) -> dict:
    return {
        "ffmpeg": find_ffmpeg(config), "ffprobe": find_ffmpeg(config, "ffprobe"),
        "yt_dlp": " ".join(ytdlp_command(config) or []) or None,
        "asr_model": str(find_asr_model(config) or "") or None,
        "sherpa_onnx": importlib.util.find_spec("sherpa_onnx") is not None,
    }


def probe_duration(path: Path, config: dict | None = None, run=subprocess.run) -> float:
    probe = find_ffmpeg(config, "ffprobe")
    if not probe:
        return 0.0
    try:
        done = run([probe, "-v", "error", "-show_entries", "format=duration",
                    "-of", "default=nw=1:nk=1", str(path)], capture_output=True, timeout=60)
        return float((done.stdout or b"").decode().strip() or 0)
    except (ValueError, subprocess.SubprocessError, OSError):
        return 0.0


def extract_frames(path: Path, out_dir: Path, count: int = 8, config: dict | None = None,
                   run=subprocess.run) -> list[Path]:
    tool = find_ffmpeg(config)
    if not tool:
        return []
    out_dir.mkdir(parents=True, exist_ok=True)
    duration = probe_duration(path, config, run)
    points = [duration * (i + 0.5) / count for i in range(count)] if duration > 0 else [0.0]
    frames = []
    for number, second in enumerate(points, start=1):
        target = out_dir / f"frame{number:02d}.jpg"
        try:
            run([tool, "-y", "-v", "error", "-ss", f"{second:.2f}", "-i", str(path),
                 "-frames:v", "1", "-vf", "scale='min(1280,iw)':-2", str(target)],
                capture_output=True, timeout=120)
        except (subprocess.SubprocessError, OSError):
            continue
        if target.is_file() and target.stat().st_size > 0:
            frames.append(target)
    return frames


def to_wav16k(src: Path, dst: Path, config: dict | None = None, run=subprocess.run) -> Path | None:
    tool = find_ffmpeg(config)
    if not tool:
        return None
    dst.parent.mkdir(parents=True, exist_ok=True)
    try:
        run([tool, "-y", "-v", "error", "-i", str(src), "-vn", "-ac", "1", "-ar", "16000",
             "-t", str(MAX_MEDIA_SECONDS), "-f", "wav", str(dst)], capture_output=True, timeout=1800)
    except (subprocess.SubprocessError, OSError):
        return None
    return dst if dst.is_file() and dst.stat().st_size > 44 else None


def download_media(url: str, out_dir: Path, audio_only: bool = True, config: dict | None = None,
                   timeout: float = 900, run=subprocess.run) -> dict:
    """用 yt-dlp 下载公开视频（不带 cookie）。返回 {ok, file, error}。"""
    command = ytdlp_command(config)
    if not command:
        return {"ok": False, "file": None, "error": "本机没有 yt-dlp"}
    out_dir.mkdir(parents=True, exist_ok=True)
    fmt = "ba/b" if audio_only else "b[height<=720]/bv*[height<=720]+ba/b"
    stem = "audio" if audio_only else "video"
    args = command + ["--no-playlist", "--no-progress", "--no-cookies-from-browser", "-f", fmt,
                      "--max-filesize", "1500M", "-o", str(out_dir / f"{stem}.%(ext)s"), "--print", "after_move:filepath"]
    ffmpeg = find_ffmpeg(config)
    if ffmpeg:
        args += ["--ffmpeg-location", str(Path(ffmpeg).parent)]
    try:
        done = run(args + [url], capture_output=True, timeout=timeout)
    except (subprocess.SubprocessError, OSError) as exc:
        return {"ok": False, "file": None, "error": f"yt-dlp 运行失败：{type(exc).__name__}"}
    stdout = (done.stdout or b"").decode("utf-8", errors="replace").strip().splitlines()
    path = Path(stdout[-1].strip()) if stdout else None
    if done.returncode != 0 or not path or not path.is_file():
        tail = (done.stderr or b"").decode("utf-8", errors="replace").strip().splitlines()[-1:] or [""]
        return {"ok": False, "file": None, "error": f"yt-dlp 下载失败：{tail[0][:200]}"}
    return {"ok": True, "file": str(path), "error": None}


def _recognizer(model_dir: Path):
    import sherpa_onnx  # type: ignore
    model = sorted(model_dir.glob("model*.onnx"), key=lambda p: ("int8" not in p.name, p.name))[0]
    return sherpa_onnx.OfflineRecognizer.from_sense_voice(
        model=str(model), tokens=str(model_dir / "tokens.txt"), use_itn=True,
        num_threads=max(1, min(8, (os.cpu_count() or 4) // 2)), language="auto")


def transcribe_wav(wav_path: Path, model_dir: Path, recognizer_factory=_recognizer) -> list[dict]:
    """按 25 秒切段转写，返回 [{start, end, text}]。"""
    import array
    recognizer = recognizer_factory(model_dir)
    segments = []
    with wave.open(str(wav_path), "rb") as handle:
        rate = handle.getframerate()
        width = handle.getsampwidth()
        if width != 2 or handle.getnchannels() != 1:
            raise ValueError("需要 16-bit 单声道 wav")
        chunk = ASR_CHUNK_SECONDS * rate
        position = 0
        while True:
            frames = handle.readframes(chunk)
            if not frames:
                break
            samples = array.array("h")
            samples.frombytes(frames)
            try:
                import numpy  # type: ignore
                floats = numpy.frombuffer(frames, dtype=numpy.int16).astype(numpy.float32) / 32768.0
            except ImportError:
                floats = [s / 32768.0 for s in samples]
            stream = recognizer.create_stream()
            stream.accept_waveform(rate, floats)
            recognizer.decode_stream(stream)
            text = (stream.result.text or "").strip()
            start = position / rate
            position += len(samples)
            if text:
                segments.append({"start": round(start, 1), "end": round(position / rate, 1), "text": text})
    return segments


def _stamp(seconds: float) -> str:
    seconds = int(seconds)
    return f"{seconds // 3600:02d}:{seconds % 3600 // 60:02d}:{seconds % 60:02d}"


def asr_media(media: Path, out_dir: Path, config: dict | None = None, run=subprocess.run,
              recognizer_factory=_recognizer) -> dict:
    """任意音视频文件 → 16k wav → SenseVoice 转写。返回 {ok, text_file, chars, segments, error}。"""
    model_dir = find_asr_model(config)
    if model_dir is None or (recognizer_factory is _recognizer and importlib.util.find_spec("sherpa_onnx") is None):
        return {"ok": False, "error": "本机没有 SenseVoice-Small 模型或 sherpa-onnx"}
    wav = to_wav16k(media, out_dir / "audio-16k.wav", config, run)
    if wav is None:
        return {"ok": False, "error": "ffmpeg 转音频失败（或本机没有 ffmpeg）"}
    try:
        segments = transcribe_wav(wav, model_dir, recognizer_factory)
    except Exception as exc:
        return {"ok": False, "error": f"转写失败：{type(exc).__name__}"}
    finally:
        try:
            wav.unlink()
        except OSError:
            pass
    text = "\n".join(f"[{_stamp(s['start'])}] {s['text']}" for s in segments)
    text_file = out_dir / "asr-transcript.txt"
    text_file.write_text(text, encoding="utf-8")
    (out_dir / "asr-segments.json").write_text(json.dumps(segments, ensure_ascii=False, indent=1), encoding="utf-8")
    plain = "".join(s["text"] for s in segments)
    return {"ok": bool(plain.strip()), "text_file": str(text_file), "chars": len(plain),
            "segments": len(segments), "model": model_dir.name,
            "error": None if plain.strip() else "转写结果为空（可能没有人声）"}


def asr_url(url: str, out_dir: Path, config: dict | None = None, timeout: float = 900,
            run=subprocess.run, recognizer_factory=_recognizer) -> dict:
    """公开视频链接 → yt-dlp 下音频 → SenseVoice 转写。下载的音频转写后删除，只留逐字稿。"""
    got = download_media(url, out_dir / "media", audio_only=True, config=config, timeout=timeout, run=run)
    if not got["ok"]:
        return {"ok": False, "error": got["error"], "stage": "download"}
    media = Path(got["file"])
    result = asr_media(media, out_dir, config, run, recognizer_factory)
    result["stage"] = "asr"
    if not (config or {}).get("video", {}).get("keep_media"):
        try:
            media.unlink()
        except OSError:
            pass
    return result


def main() -> int:
    import argparse
    parser = argparse.ArgumentParser(description="破万卷本机视频工具（ffmpeg / yt-dlp / SenseVoice）")
    sub = parser.add_subparsers(dest="cmd", required=True)
    sub.add_parser("status")
    one = sub.add_parser("asr-url")
    one.add_argument("--url", required=True)
    one.add_argument("--out", required=True)
    two = sub.add_parser("asr-file")
    two.add_argument("--file", required=True)
    two.add_argument("--out", required=True)
    args = parser.parse_args()
    if args.cmd == "status":
        data = tool_status()
    elif args.cmd == "asr-url":
        data = asr_url(args.url, Path(args.out))
    else:
        data = asr_media(Path(args.file), Path(args.out))
    print(json.dumps(data, ensure_ascii=False, indent=2))
    return 0 if data.get("ok", True) else 1


if __name__ == "__main__":
    raise SystemExit(main())
