const inputPath = document.getElementById("inputPath");
const outputBase = document.getElementById("outputBase");
const outputPreview = document.getElementById("outputPreview");
const resultPath = document.getElementById("resultPath");
const segmentMinutes = document.getElementById("segmentMinutes");
const segmentPreview = document.getElementById("segmentPreview");
const statusLabel = document.getElementById("statusLabel");
const statusMeta = document.getElementById("statusMeta");
const progressBar = document.getElementById("progressBar");
const logEl = document.getElementById("log");
const form = document.getElementById("splitForm");
const startButton = document.getElementById("startSplit");
const resetButton = document.getElementById("resetForm");
const pickInput = document.getElementById("pickInput");
const pickOutput = document.getElementById("pickOutput");

let jobId = null;
let pollTimer = null;
let logSeen = 0;

function setStatus(label, meta) {
  statusLabel.textContent = label;
  statusMeta.textContent = meta;
}

function setProgress(current, total) {
  if (!total) {
    progressBar.style.width = "0%";
    return;
  }
  const pct = Math.min(100, Math.round((current / total) * 100));
  progressBar.style.width = `${pct}%`;
}

function setProgressPercent(percent) {
  if (percent === null || percent === undefined || Number.isNaN(percent)) {
    return;
  }
  const pct = Math.min(100, Math.max(0, Math.round(percent)));
  progressBar.style.width = `${pct}%`;
}

function appendLog(lines) {
  if (!lines.length) return;
  const fragment = document.createDocumentFragment();
  lines.forEach((line) => {
    const div = document.createElement("div");
    div.textContent = line;
    fragment.appendChild(div);
  });
  logEl.appendChild(fragment);
  logEl.scrollTop = logEl.scrollHeight;
}

function formatSeconds(seconds) {
  if (seconds === null || seconds === undefined || Number.isNaN(seconds)) {
    return "-";
  }
  const total = Math.max(0, Math.floor(seconds));
  const hrs = Math.floor(total / 3600);
  const mins = Math.floor((total % 3600) / 60);
  const secs = total % 60;
  if (hrs > 0) {
    return `${hrs}:${String(mins).padStart(2, "0")}:${String(secs).padStart(2, "0")}`;
  }
  return `${String(mins).padStart(2, "0")}:${String(secs).padStart(2, "0")}`;
}

function getSegmentMinutes() {
  if (!segmentMinutes) return null;
  const raw = segmentMinutes.value.trim();
  if (!raw) return null;
  const minutes = Number.parseFloat(raw);
  if (!Number.isFinite(minutes) || minutes <= 0) {
    return null;
  }
  return minutes;
}

function updateSegmentPreview() {
  if (!segmentPreview) return;
  const minutes = getSegmentMinutes();
  if (minutes === null) {
    segmentPreview.textContent = "无效";
    return;
  }
  segmentPreview.textContent = formatSeconds(minutes * 60);
}

function baseNameFromPath(path) {
  if (!path) return "";
  const normalized = path.replace(/\\/g, "/");
  const parts = normalized.split("/");
  const file = parts[parts.length - 1] || "";
  return file.replace(/\.[^/.]+$/, "");
}

function joinPath(base, name) {
  if (!base) return "";
  const sep = base.includes("\\") ? "\\" : "/";
  const cleaned = base.endsWith("\\") || base.endsWith("/") ? base.slice(0, -1) : base;
  return `${cleaned}${sep}${name}`;
}

function updatePreview() {
  const base = outputBase.value.trim();
  const input = inputPath.value.trim();
  const name = baseNameFromPath(input);
  if (base && name) {
    const preview = joinPath(base, name);
    outputPreview.textContent = preview;
    resultPath.textContent = preview;
  } else {
    outputPreview.textContent = "请先选择路径";
    resultPath.textContent = "-";
  }
  updateSegmentPreview();
}

async function pick(kind) {
  const kindLabel = kind === "input" ? "文件" : "文件夹";
  setStatus("等待选择", `正在打开${kindLabel}选择器`);
  try {
    const res = await fetch(`/api/pick?kind=${kind}`);
    const data = await res.json();
    if (!res.ok) {
      throw new Error(data.error || "选择器打开失败");
    }
    if (data.path) {
      if (kind === "input") {
        inputPath.value = data.path;
      } else {
        outputBase.value = data.path;
      }
      updatePreview();
      setStatus("就绪", "选择完成");
    } else {
      setStatus("空闲", "未选择任何路径");
    }
  } catch (err) {
    setStatus("错误", err.message);
  }
}

async function startSplit(event) {
  event.preventDefault();
  const input = inputPath.value.trim();
  const output = outputBase.value.trim();
  const minutes = getSegmentMinutes();

  if (!input || !output) {
    setStatus("信息不完整", "请选择源视频和目标目录");
    return;
  }
  if (minutes === null) {
    setStatus("分段时长无效", "请输入大于 0 的分钟数");
    return;
  }

  logEl.textContent = "";
  logSeen = 0;
  setProgress(0, 0);
  startButton.disabled = true;
  resetButton.disabled = true;
  pickInput.disabled = true;
  pickOutput.disabled = true;

  setStatus("开始", "正在创建任务");

  try {
    const res = await fetch("/api/split", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        input_path: input,
        output_base: output,
        segment_minutes: minutes,
      }),
    });
    const data = await res.json();
    if (!res.ok) {
      throw new Error(data.error || "启动失败");
    }
    jobId = data.job_id;
    setStatus("切分中", "正在切分视频");
    pollTimer = setInterval(pollStatus, 1000);
  } catch (err) {
    setStatus("错误", err.message);
    startButton.disabled = false;
    resetButton.disabled = false;
    pickInput.disabled = false;
    pickOutput.disabled = false;
  }
}

async function pollStatus() {
  if (!jobId) return;
  try {
    const res = await fetch(`/api/status/${jobId}`);
    const data = await res.json();
    if (!res.ok) {
      throw new Error(data.error || "获取状态失败");
    }

    const total = data.total || 0;
    const current = data.current || 0;
    if (typeof data.overall_percent === "number") {
      setProgressPercent(data.overall_percent);
    } else {
      setProgress(current, total);
    }

    if (Array.isArray(data.log) && data.log.length > logSeen) {
      appendLog(data.log.slice(logSeen));
      logSeen = data.log.length;
    }

    if (data.output_dir) {
      resultPath.textContent = data.output_dir;
      outputPreview.textContent = data.output_dir;
    }

    let label = "切分中";
    let meta = data.message || "处理中";
    if (data.status === "queued") {
      label = "排队中";
      meta = data.message || "等待开始";
    } else if (data.status === "completed") {
      label = "完成";
      meta = "切分完成";
    } else if (data.status === "error") {
      label = "错误";
      meta = data.message || "切分失败";
    } else if (data.status === "running") {
      const segIndex = data.segment_index || current;
      const segTotal = data.total || total;
      const segPercent = Number.isFinite(data.segment_percent)
        ? Math.round(data.segment_percent)
        : null;
      const segTime = Number.isFinite(data.segment_out_time)
        ? formatSeconds(data.segment_out_time)
        : "-";
      const segLength = Number.isFinite(data.segment_length)
        ? formatSeconds(data.segment_length)
        : "-";
      if (segIndex && segTotal) {
        meta = `第 ${segIndex} 段 / 共 ${segTotal} 段`;
      }
      if (segPercent !== null) {
        meta += ` ${segPercent}%`;
      }
      if (segTime !== "-" && segLength !== "-") {
        meta += `（${segTime} / ${segLength}）`;
      }
      if (data.speed) {
        meta += ` 速度 ${data.speed}`;
      }
    }
    setStatus(label, meta);
    if (data.status === "completed" || data.status === "error") {
      cleanupPolling();
    }
  } catch (err) {
    setStatus("错误", err.message);
    cleanupPolling();
  }
}

function cleanupPolling() {
  if (pollTimer) {
    clearInterval(pollTimer);
    pollTimer = null;
  }
  startButton.disabled = false;
  resetButton.disabled = false;
  pickInput.disabled = false;
  pickOutput.disabled = false;
}

function resetForm() {
  if (pollTimer) return;
  inputPath.value = "";
  outputBase.value = "";
  logEl.textContent = "";
  logSeen = 0;
  jobId = null;
  setProgress(0, 0);
  updatePreview();
  setStatus("空闲", "等待选择");
}

inputPath.addEventListener("input", updatePreview);
outputBase.addEventListener("input", updatePreview);
if (segmentMinutes) {
  segmentMinutes.addEventListener("input", updateSegmentPreview);
}
pickInput.addEventListener("click", () => pick("input"));
pickOutput.addEventListener("click", () => pick("output"));
form.addEventListener("submit", startSplit);
resetButton.addEventListener("click", resetForm);

updatePreview();
updateSegmentPreview();
