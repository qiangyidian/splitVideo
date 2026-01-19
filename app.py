import math
import os
import shutil
import subprocess
import threading
import uuid
import logging
import time
from datetime import datetime

from flask import Flask, jsonify, render_template, request

# 配置日志
logging.basicConfig(
    level=logging.DEBUG,
    format='[%(asctime)s] %(levelname)s: %(message)s',
    datefmt='%H:%M:%S'
)
logger = logging.getLogger(__name__)

DEFAULT_SEGMENT_SECONDS = 3600
MIN_SEGMENT_SECONDS = 60
MAX_SEGMENT_SECONDS = 720 * 60
REMAINDER_EPSILON = 1.0

app = Flask(__name__)

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
LOCAL_FFMPEG_BIN = os.path.join(BASE_DIR, "tools", "ffmpeg", "bin")
if os.path.isdir(LOCAL_FFMPEG_BIN):
    os.environ["PATH"] = LOCAL_FFMPEG_BIN + os.pathsep + os.environ.get(
        "PATH", ""
    )


def _find_ffmpeg():
    """查找 ffmpeg 可执行文件路径"""
    # 优先检查本地 tools 目录
    if os.path.isdir(LOCAL_FFMPEG_BIN):
        local_ffmpeg = os.path.join(LOCAL_FFMPEG_BIN, "ffmpeg.exe")
        local_ffprobe = os.path.join(LOCAL_FFMPEG_BIN, "ffprobe.exe")
        if os.path.isfile(local_ffmpeg) and os.path.isfile(local_ffprobe):
            return local_ffmpeg, local_ffprobe
    # 回退到系统 PATH 搜索
    ffmpeg_path = shutil.which("ffmpeg")
    ffprobe_path = shutil.which("ffprobe")
    return ffmpeg_path, ffprobe_path


def _check_ffmpeg_available():
    """检查 ffmpeg 是否可用"""
    ffmpeg_path, ffprobe_path = _find_ffmpeg()
    return ffmpeg_path is not None and ffprobe_path is not None


def _parse_segment_seconds(value):
    if value is None or value == "":
        return DEFAULT_SEGMENT_SECONDS
    try:
        minutes = float(value)
    except (TypeError, ValueError):
        return None
    if minutes <= 0:
        return None
    seconds = int(round(minutes * 60))
    if seconds < MIN_SEGMENT_SECONDS or seconds > MAX_SEGMENT_SECONDS:
        return None
    return seconds

JOBS = {}
JOBS_LOCK = threading.Lock()


def _log_job(job_id, message):
    timestamp = datetime.now().strftime("%H:%M:%S")
    with JOBS_LOCK:
        job = JOBS.get(job_id)
        if not job:
            return
        job["log"].append(f"[{timestamp}] {message}")
        job["message"] = message


def _update_job(job_id, **kwargs):
    with JOBS_LOCK:
        job = JOBS.get(job_id)
        if not job:
            return
        job.update(kwargs)


def _ffprobe_duration(path, ffprobe_path):
    cmd = [
        ffprobe_path,
        "-v",
        "error",
        "-show_entries",
        "format=duration",
        "-of",
        "default=noprint_wrappers=1:nokey=1",
        path,
    ]
    result = subprocess.run(cmd, capture_output=True, text=True)
    if result.returncode != 0:
        raise RuntimeError(result.stderr.strip() or "ffprobe 执行失败")
    value = result.stdout.strip()
    if not value:
        raise RuntimeError("ffprobe 未返回时长")
    return float(value)


def _create_unique_dir(base_dir, base_name):
    candidate = os.path.join(base_dir, base_name)
    if not os.path.exists(candidate):
        os.makedirs(candidate, exist_ok=True)
        return candidate
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    candidate = os.path.join(base_dir, f"{base_name}_{stamp}")
    os.makedirs(candidate, exist_ok=True)
    return candidate


def _build_ffmpeg_cmd(ffmpeg_path, input_path, output_path, start, length):
    return [
        ffmpeg_path,
        "-hide_banner",
        "-nostats",
        "-loglevel",
        "error",
        "-progress",
        "pipe:1",
        "-ss",
        f"{start}",
        "-t",
        f"{length}",
        "-i",
        input_path,
        "-c:v",
        "libx264",
        "-preset",
        "fast",
        "-crf",
        "18",
        "-c:a",
        "aac",
        "-b:a",
        "192k",
        "-movflags",
        "+faststart",
        "-y",
        output_path,
    ]


def _parse_out_time(value):
    value = (value or "").strip()
    if not value or value == "N/A":
        return None
    parts = value.split(":")
    if len(parts) == 3:
        try:
            hours = int(parts[0])
            minutes = int(parts[1])
            seconds = float(parts[2])
            return hours * 3600 + minutes * 60 + seconds
        except ValueError:
            return None
    try:
        return float(value)
    except ValueError:
        return None


def _parse_out_time_ms(value):
    value = (value or "").strip()
    if not value.isdigit():
        return None
    raw = int(value)
    return raw / 1_000


def _parse_out_time_us(value):
    value = (value or "").strip()
    if not value.isdigit():
        return None
    raw = int(value)
    return raw / 1_000_000


def _run_ffmpeg_segment(
    job_id,
    ffmpeg_path,
    input_path,
    output_path,
    start,
    length,
    seg_index,
    total,
    duration,
):
    cmd = _build_ffmpeg_cmd(ffmpeg_path, input_path, output_path, start, length)
    process = subprocess.Popen(
        cmd,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        bufsize=1,
        universal_newlines=True,
    )

    last_log_percent = -5
    last_log_time = time.monotonic()
    speed = ""
    extra_lines = []

    if process.stdout:
        for raw in process.stdout:
            line = raw.strip()
            if not line:
                continue
            if line.startswith("speed="):
                speed = line.split("=", 1)[1].strip()
                continue

            out_seconds = None
            if line.startswith("out_time="):
                out_seconds = _parse_out_time(line.split("=", 1)[1])
            elif line.startswith("out_time_ms="):
                out_seconds = _parse_out_time_ms(line.split("=", 1)[1])
            elif line.startswith("out_time_us="):
                out_seconds = _parse_out_time_us(line.split("=", 1)[1])

            if out_seconds is not None:
                percent = 0
                if length > 0:
                    percent = min(100, int(out_seconds / length * 100))
                overall = 0
                if duration > 0:
                    overall = min(100, int((start + out_seconds) / duration * 100))
                _update_job(
                    job_id,
                    segment_out_time=out_seconds,
                    segment_percent=percent,
                    overall_percent=overall,
                    speed=speed,
                    message=f"分段 {seg_index}/{total} {percent}% 速度 {speed or '-'}",
                )
                now = time.monotonic()
                if percent >= last_log_percent + 5 or now - last_log_time >= 20:
                    _log_job(
                        job_id,
                        f"分段 {seg_index}/{total} 进度 {percent}% 速度 {speed or '-'}",
                    )
                    last_log_percent = percent
                    last_log_time = now
                continue

            if line.startswith("progress=") and line.split("=", 1)[1].strip() == "end":
                break

            if "=" not in line:
                extra_lines.append(line)
                if len(extra_lines) > 5:
                    extra_lines.pop(0)

    return_code = process.wait()
    if return_code != 0:
        detail = "; ".join(extra_lines).strip()
        raise RuntimeError(detail or "ffmpeg 执行失败")


def _split_video(job_id, input_path, output_base, segment_seconds):
    try:
        _update_job(job_id, status="running")
        ffmpeg_path, ffprobe_path = _find_ffmpeg()
        if not ffmpeg_path or not ffprobe_path:
            raise RuntimeError("未找到 ffmpeg/ffprobe，请安装并加入 PATH")

        _log_job(
            job_id,
            f"分段时长: {segment_seconds / 60:.0f} 分钟",
        )
        _log_job(job_id, "正在读取视频时长")
        duration = _ffprobe_duration(input_path, ffprobe_path)
        full_segments = 0
        if segment_seconds > 0:
            full_segments = int(duration // segment_seconds)
        remainder = max(0.0, duration - (full_segments * segment_seconds))
        if full_segments == 0 and duration > 0:
            total = 1
        else:
            total = full_segments + (1 if remainder > REMAINDER_EPSILON else 0)
        total = max(1, total)
        _update_job(job_id, total=total, duration=duration)
        _log_job(
            job_id,
            (
                "计算分段: 时长 {:.2f}s, 分段 {:.2f}s, 完整段 {}, 余量 {:.2f}s"
            ).format(duration, segment_seconds, full_segments, remainder),
        )
        if 0 < remainder <= REMAINDER_EPSILON:
            _log_job(job_id, "尾段不足 1 秒，自动忽略")

        base_name = os.path.splitext(os.path.basename(input_path))[0]
        output_dir = _create_unique_dir(output_base, base_name)
        _update_job(job_id, output_dir=output_dir)
        _log_job(job_id, f"输出目录: {output_dir}")

        ext = ".mp4"
        for idx in range(total):
            start = idx * segment_seconds
            length = min(segment_seconds, duration - start)
            if length <= 0:
                continue

            part_name = f"{base_name}_part{str(idx + 1).zfill(3)}{ext}"
            output_path = os.path.join(output_dir, part_name)

            _update_job(
                job_id,
                segment_index=idx + 1,
                segment_length=length,
                segment_out_time=0,
                segment_percent=0,
                overall_percent=int(start / duration * 100) if duration > 0 else 0,
                speed="",
                message=f"分段 {idx + 1}/{total} 0% 速度 -",
            )
            _log_job(
                job_id,
                f"分段 {idx + 1}/{total} 起点 {start:.2f}s 时长 {length:.2f}s",
            )
            _run_ffmpeg_segment(
                job_id,
                ffmpeg_path,
                input_path,
                output_path,
                start,
                length,
                idx + 1,
                total,
                duration,
            )
            _update_job(
                job_id,
                segment_out_time=length,
                segment_percent=100,
                overall_percent=min(
                    100, int(((start + length) / duration) * 100)
                )
                if duration > 0
                else 100,
            )
            _update_job(job_id, current=idx + 1)

        _update_job(
            job_id,
            status="completed",
            current=total,
            overall_percent=100,
            segment_percent=100,
        )
        _log_job(job_id, "完成")
    except Exception as exc:
        _update_job(job_id, status="error")
        _log_job(job_id, f"错误: {exc}")


def _pick_input():
    """使用 Windows 原生对话框选择视频文件"""
    logger.info("开始选择视频文件...")
    if os.name != "nt":
        raise RuntimeError("仅支持 Windows 系统")

    ps_script = '''
Add-Type -AssemblyName System.Windows.Forms
$dialog = New-Object System.Windows.Forms.OpenFileDialog
$dialog.Title = "选择视频文件"
$dialog.Filter = "视频文件|*.mp4;*.mkv;*.mov;*.avi;*.m4v;*.wmv;*.flv;*.webm|所有文件|*.*"
$form = New-Object System.Windows.Forms.Form
$form.TopMost = $true
$result = $dialog.ShowDialog($form)
if ($result -eq [System.Windows.Forms.DialogResult]::OK) {
    $dialog.FileName
}
'''
    logger.debug(f"PowerShell 脚本: {ps_script}")
    try:
        result = subprocess.run(
            ["powershell", "-NoProfile", "-Command", ps_script],
            capture_output=True,
            text=True,
            timeout=120,
        )
        logger.info(f"PowerShell 返回码: {result.returncode}")
        logger.info(f"PowerShell stdout: {result.stdout.strip()}")
        if result.stderr:
            logger.error(f"PowerShell stderr: {result.stderr}")
        return result.stdout.strip()
    except subprocess.TimeoutExpired:
        logger.error("文件选择对话框超时")
        raise RuntimeError("文件选择超时")
    except Exception as exc:
        logger.exception(f"文件选择出错: {exc}")
        raise


def _pick_output():
    """使用 Windows 原生对话框选择输出文件夹"""
    logger.info("开始选择输出文件夹...")
    if os.name != "nt":
        raise RuntimeError("仅支持 Windows 系统")

    ps_script = '''
Add-Type -AssemblyName System.Windows.Forms
$dialog = New-Object System.Windows.Forms.FolderBrowserDialog
$dialog.Description = "选择输出文件夹"
$form = New-Object System.Windows.Forms.Form
$form.TopMost = $true
$result = $dialog.ShowDialog($form)
if ($result -eq [System.Windows.Forms.DialogResult]::OK) {
    $dialog.SelectedPath
}
'''
    logger.debug(f"PowerShell 脚本: {ps_script}")
    try:
        result = subprocess.run(
            ["powershell", "-NoProfile", "-Command", ps_script],
            capture_output=True,
            text=True,
            timeout=120,
        )
        logger.info(f"PowerShell 返回码: {result.returncode}")
        logger.info(f"PowerShell stdout: {result.stdout.strip()}")
        if result.stderr:
            logger.error(f"PowerShell stderr: {result.stderr}")
        return result.stdout.strip()
    except subprocess.TimeoutExpired:
        logger.error("文件夹选择对话框超时")
        raise RuntimeError("文件夹选择超时")
    except Exception as exc:
        logger.exception(f"文件夹选择出错: {exc}")
        raise


@app.route("/")
def index():
    return render_template("index.html")


@app.get("/api/pick")
def api_pick():
    kind = (request.args.get("kind") or "").strip()
    logger.info(f"收到文件选择请求: kind={kind}")
    try:
        if kind == "input":
            path = _pick_input()
        elif kind == "output":
            path = _pick_output()
        else:
            logger.warning(f"无效的选择类型: {kind}")
            return jsonify({"error": "选择类型无效"}), 400
        logger.info(f"文件选择结果: {path}")
        return jsonify({"path": path})
    except Exception as exc:
        logger.exception(f"文件选择失败: {exc}")
        return jsonify({"error": str(exc)}), 500


@app.post("/api/split")
def api_split():
    data = request.get_json(silent=True) or {}
    input_path = (data.get("input_path") or "").strip()
    output_base = (data.get("output_base") or "").strip()
    segment_seconds = _parse_segment_seconds(data.get("segment_minutes"))

    if not input_path or not output_base:
        return jsonify({"error": "需要填写源视频和目标文件夹"}), 400
    if segment_seconds is None:
        return jsonify({"error": "分段时长无效，请输入 1-720 分钟"}), 400
    if not os.path.isfile(input_path):
        return jsonify({"error": "未找到源文件"}), 400
    if not os.path.isdir(output_base):
        return jsonify({"error": "未找到目标文件夹"}), 400
    if not _check_ffmpeg_available():
        return jsonify({"error": "未找到 ffmpeg/ffprobe，请安装并加入 PATH"}), 400

    job_id = uuid.uuid4().hex
    with JOBS_LOCK:
        JOBS[job_id] = {
            "status": "queued",
            "message": "已排队",
            "current": 0,
            "total": 0,
            "duration": 0,
            "segment_seconds": segment_seconds,
            "segment_index": 0,
            "segment_length": 0,
            "segment_out_time": 0,
            "segment_percent": 0,
            "overall_percent": 0,
            "speed": "",
            "output_dir": "",
            "log": [],
        }

    thread = threading.Thread(
        target=_split_video,
        args=(job_id, input_path, output_base, segment_seconds),
        daemon=True,
    )
    thread.start()

    return jsonify({"job_id": job_id})


@app.get("/api/status/<job_id>")
def api_status(job_id):
    with JOBS_LOCK:
        job = JOBS.get(job_id)
        if not job:
            return jsonify({"error": "任务不存在"}), 404
        return jsonify(job)


if __name__ == "__main__":
    import webbrowser

    url = "http://127.0.0.1:8765"

    def _open_browser():
        webbrowser.open(url)

    threading.Timer(1.0, _open_browser).start()
    app.run(
        host="127.0.0.1",
        port=8765,
        debug=False,
        use_reloader=False,
        threaded=True,
    )
