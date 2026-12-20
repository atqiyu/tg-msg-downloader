export function formatBytes(value?: number | null): string {
  if (value === null || value === undefined || Number.isNaN(value)) return "—";
  if (value < 1024) return `${Math.round(value)} B`;
  const units = ["KB", "MB", "GB", "TB"];
  let size = value;
  for (const unit of units) {
    size /= 1024;
    if (size < 1024) {
      return `${size >= 100 ? size.toFixed(0) : size >= 10 ? size.toFixed(1) : size.toFixed(2)} ${unit}`;
    }
  }
  return `${size.toFixed(1)} PB`;
}

export function formatSpeed(value?: number | null): string {
  if (!value || value <= 0) return "—";
  return `${formatBytes(value)}/s`;
}

export function formatEta(seconds?: number | null): string {
  if (seconds === null || seconds === undefined) return "—";
  if (seconds < 60) return `${Math.max(0, Math.round(seconds))} 秒`;
  const minutes = Math.floor(seconds / 60);
  const rest = Math.round(seconds % 60);
  if (minutes < 60) return `${minutes} 分 ${rest} 秒`;
  const hours = Math.floor(minutes / 60);
  return `${hours} 小时 ${minutes % 60} 分`;
}

export function formatDuration(seconds?: number | null): string {
  if (seconds === null || seconds === undefined) return "—";
  const total = Math.round(seconds);
  const h = Math.floor(total / 3600);
  const m = Math.floor((total % 3600) / 60);
  const s = total % 60;
  if (h > 0) return `${h}:${String(m).padStart(2, "0")}:${String(s).padStart(2, "0")}`;
  return `${m}:${String(s).padStart(2, "0")}`;
}

function safeDate(iso?: string | null): Date | null {
  if (!iso) return null;
  const date = new Date(iso);
  return Number.isNaN(date.getTime()) ? null : date;
}

export function formatDateTime(iso?: string | null): string {
  const date = safeDate(iso);
  if (!date) return "—";
  return new Intl.DateTimeFormat("zh-CN", {
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
    hour12: false,
  }).format(date);
}

export function formatShortDate(iso?: string | null): string {
  const date = safeDate(iso);
  if (!date) return "—";
  const now = new Date();
  const sameYear = date.getFullYear() === now.getFullYear();
  return new Intl.DateTimeFormat("zh-CN", {
    ...(sameYear ? {} : { year: "numeric" as const }),
    month: "2-digit",
    day: "2-digit",
  }).format(date);
}

export function formatTime(iso?: string | null): string {
  const date = safeDate(iso);
  if (!date) return "";
  return new Intl.DateTimeFormat("zh-CN", {
    hour: "2-digit",
    minute: "2-digit",
    hour12: false,
  }).format(date);
}

export function formatRelative(iso?: string | null): string {
  const date = safeDate(iso);
  if (!date) return "—";
  const diff = Date.now() - date.getTime();
  if (diff < 60_000) return "刚刚";
  if (diff < 3_600_000) return `${Math.floor(diff / 60_000)} 分钟前`;
  if (diff < 86_400_000) return `${Math.floor(diff / 3_600_000)} 小时前`;
  if (diff < 7 * 86_400_000) return `${Math.floor(diff / 86_400_000)} 天前`;
  return formatDateTime(iso);
}

const AVATAR_GRADIENTS = [
  "linear-gradient(135deg, #3b82f6 0%, #7c3aed 100%)",
  "linear-gradient(135deg, #06b6d4 0%, #2563eb 100%)",
  "linear-gradient(135deg, #f59e0b 0%, #ef4444 100%)",
  "linear-gradient(135deg, #10b981 0%, #0d9488 100%)",
  "linear-gradient(135deg, #ec4899 0%, #8b5cf6 100%)",
  "linear-gradient(135deg, #6366f1 0%, #22d3ee 100%)",
  "linear-gradient(135deg, #f97316 0%, #db2777 100%)",
  "linear-gradient(135deg, #14b8a6 0%, #3b82f6 100%)",
];

export function gradientFor(seed: string | number): string {
  const text = String(seed);
  let hash = 0;
  for (let i = 0; i < text.length; i += 1) {
    hash = (hash * 31 + text.charCodeAt(i)) >>> 0;
  }
  return AVATAR_GRADIENTS[hash % AVATAR_GRADIENTS.length];
}

export function initialsFor(title: string): string {
  const clean = (title || "?").trim();
  if (!clean) return "?";
  const first = Array.from(clean)[0];
  return /[a-zA-Z0-9]/.test(first) ? first.toUpperCase() : first;
}

export function statusLabel(status: string): string {
  switch (status) {
    case "queued":
      return "排队中";
    case "running":
      return "下载中";
    case "completed":
      return "已完成";
    case "failed":
      return "失败";
    case "cancelled":
      return "已取消";
    default:
      return status;
  }
}

export function stageLabel(stage: string): string {
  switch (stage) {
    case "queued":
      return "排队等待中";
    case "resolving":
      return "正在解析消息…";
    case "downloading":
      return "正在下载媒体…";
    case "completed":
      return "下载完成";
    case "failed":
      return "下载失败";
    case "cancelled":
      return "已取消";
    default:
      return stage;
  }
}

export function qualityLabel(value?: string | null): string {
  if (!value) return "原始画质";
  const map: Record<string, string> = {
    original: "原始画质",
    orig: "原始画质",
    best: "最佳画质",
    worst: "最低画质",
  };
  return map[value.toLowerCase()] ?? value;
}

export function previewUrl(artifactUrl: string): string {
  return `${artifactUrl}${artifactUrl.includes("?") ? "&" : "?"}inline=1`;
}

export function avatarUrl(
  chatId: string | number,
  photoId?: string | number | null,
): string {
  const base = `/api/chats/${encodeURIComponent(String(chatId))}/avatar`;
  return photoId ? `${base}?v=${encodeURIComponent(String(photoId))}` : base;
}

export function thumbnailUrl(
  chatId: string | number,
  messageId: number,
  version?: string | number | null,
): string {
  const base = `/api/chats/${encodeURIComponent(String(chatId))}/messages/${messageId}/thumbnail`;
  return version !== null && version !== undefined
    ? `${base}?v=${encodeURIComponent(String(version))}`
    : base;
}

export function chatTypeLabel(type: string): string {
  switch (type) {
    case "channel":
      return "频道";
    case "supergroup":
      return "超级群";
    case "group":
      return "群组";
    case "private":
      return "私聊";
    default:
      return type || "未知";
  }
}

export function fileKindLabel(name: string): string {
  const lower = name.toLowerCase();
  if (lower.endsWith(".json")) return "JSON";
  if (lower.endsWith(".txt")) return "TXT";
  if (/\.(jpg|jpeg|png|webp|gif)$/.test(lower)) return "图片";
  if (/\.(mp4|mov|mkv|webm)$/.test(lower)) return "视频";
  if (/\.(mp3|m4a|ogg|flac|opus|wav)$/.test(lower)) return "音频";
  return "文件";
}
