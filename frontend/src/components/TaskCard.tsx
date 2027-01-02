import { useState, type MouseEvent as ReactMouseEvent } from "react";
import {
  AlertCircle,
  ArrowRight,
  Check,
  CheckCircle2,
  Clock3,
  Eye,
  Loader2,
  Square,
  XCircle,
} from "lucide-react";
import { useApp } from "../AppContext";
import type { Task } from "../types";
import {
  formatBytes,
  formatEta,
  formatRelative,
  formatSpeed,
  qualityLabel,
  stageLabel,
  statusLabel,
} from "../format";
import { TaskPreviewModal } from "./TaskPreviewModal";
import { TaskResultView } from "./TaskResult";

const STATUS_ICONS = {
  queued: Clock3,
  running: Loader2,
  completed: CheckCircle2,
  failed: AlertCircle,
  cancelled: XCircle,
};

export function StatusPill({ status }: { status: Task["status"] }) {
  const Icon = STATUS_ICONS[status];
  return (
    <span className={`status-pill status-${status}`}>
      <Icon size={13} className={status === "running" ? "spin" : ""} />
      {statusLabel(status)}
    </span>
  );
}

export function TaskProgressBlock({ task }: { task: Task }) {
  const { progress } = task;
  const active = task.status === "queued" || task.status === "running";
  if (!active) return null;
  const hasPercent = progress.percent !== null && progress.percent !== undefined;
  const queued = task.status === "queued" || progress.stage === "queued";
  const resolving = progress.stage === "resolving";

  return (
    <div className="task-progress">
      <div className="progress-head">
        <div className="progress-stage">
          {task.cancel_requested
            ? "正在取消…"
            : queued
              ? stageLabel("queued")
              : resolving
                ? stageLabel("resolving")
                : progress.file_name
                  ? `正在下载 ${progress.file_name}`
                  : stageLabel(progress.stage)}
        </div>
        {hasPercent && <div className="progress-percent">{progress.percent!.toFixed(1)}%</div>}
      </div>
      <div className={`progress-track ${!hasPercent ? "indeterminate" : ""}`}>
        <div
          className="progress-fill"
          style={hasPercent ? { width: `${Math.min(100, progress.percent!)}%` } : undefined}
        />
      </div>
      <div className="progress-stats">
        {progress.total ? (
          <span>
            {formatBytes(progress.current)} / {formatBytes(progress.total)}
          </span>
        ) : (
          <span>{queued ? "等待空闲下载槽位" : "等待 Telegram 返回文件信息"}</span>
        )}
        {progress.speed ? <span>{formatSpeed(progress.speed)}</span> : null}
        {progress.eta !== null && progress.eta !== undefined ? (
          <span>剩余 {formatEta(progress.eta)}</span>
        ) : null}
      </div>
    </div>
  );
}

export function TaskOptions({ task }: { task: Task }) {
  const { request, result } = task;
  const items: string[] = [];
  const messageIds = result?.message_ids ?? [];
  if (messageIds.length > 1) {
    items.push(`相册 · ${messageIds.length} 项`);
  } else if (!result && request.album) {
    items.push("自动识别相册");
  }
  if (request.comments) items.push("评论");
  if (request.no_media) items.push("仅元数据");
  if (request.quality) items.push(qualityLabel(request.quality));
  if (!items.length) return null;
  return (
    <div className="option-chips">
      {items.map((item) => (
        <span className="option-chip" key={item}>
          {item}
        </span>
      ))}
    </div>
  );
}

export function TaskCard({
  task,
  selectionMode = false,
  selected = false,
  onToggleSelect,
}: {
  task: Task;
  selectionMode?: boolean;
  selected?: boolean;
  onToggleSelect?: (taskId: string) => void;
}) {
  const { cancelTask, openTask } = useApp();
  const [previewOpen, setPreviewOpen] = useState(false);
  const active = task.status === "queued" || task.status === "running";
  const canPreview = task.status === "completed" && Boolean(task.result);
  const canSelect = selectionMode && !active;

  const handleCardClick = (event: ReactMouseEvent<HTMLElement>) => {
    if (!canSelect) return;
    const target = event.target as HTMLElement | null;
    if (target?.closest("button, a, input, summary, details")) return;
    onToggleSelect?.(task.id);
  };

  return (
    <article
      className={`task-card task-status-${task.status} ${
        selectionMode ? "selection-mode" : ""
      } ${selected ? "is-selected" : ""} ${canSelect ? "is-selectable" : ""}`}
      onClick={handleCardClick}
    >
      <div className="task-head">
        <div className="task-head-main">
          {selectionMode && (
            <button
              type="button"
              className={`task-select-box ${selected ? "checked" : ""}`}
              disabled={!canSelect}
              aria-label={selected ? "取消选择该记录" : "选择该记录"}
              aria-pressed={selected}
              onClick={(event) => {
                event.stopPropagation();
                if (canSelect) onToggleSelect?.(task.id);
              }}
            >
              {selected && <Check size={14} strokeWidth={3} />}
            </button>
          )}
          <StatusPill status={task.status} />
          <span className="task-target" title={task.request.target}>
            {task.request.target}
          </span>
          <TaskOptions task={task} />
        </div>
        <div className="task-head-side">
          <span className="task-time">{formatRelative(task.created_at)}</span>
          {active && (
            <button
              type="button"
              className="btn btn-sm btn-ghost btn-cancel"
              onClick={() => void cancelTask(task.id)}
              disabled={task.cancel_requested}
            >
              <Square size={12} />
              {task.cancel_requested ? "取消中" : "取消"}
            </button>
          )}
        </div>
      </div>

      {active && <TaskProgressBlock task={task} />}

      {task.status === "failed" && (
        <div className="task-error">
          <AlertCircle size={16} />
          <span>{task.error || "下载失败"}</span>
        </div>
      )}

      {task.status === "completed" && task.result && (
        <div className="task-card-result">
          <TaskResultView task={task} variant="card" />
        </div>
      )}

      <div className="task-foot">
        <div className="task-foot-actions">
          {canPreview && (
            <button
              type="button"
              className="text-btn"
              onClick={() => setPreviewOpen(true)}
            >
              <Eye size={14} />
              预览内容
            </button>
          )}
          <button type="button" className="text-btn" onClick={() => openTask(task.id)}>
            查看详情
            <ArrowRight size={14} />
          </button>
        </div>
        {task.logs.length > 0 && (
          <details className="log-details">
            <summary>执行日志（{task.logs.length}）</summary>
            <div className="log-list">
              {task.logs.map((entry, index) => (
                <div className={`log-line log-${entry.level}`} key={`${entry.time}-${index}`}>
                  <span className="log-time">
                    {new Date(entry.time).toLocaleTimeString("zh-CN", { hour12: false })}
                  </span>
                  <span>{entry.message}</span>
                </div>
              ))}
            </div>
          </details>
        )}
      </div>
      {canPreview && (
        <TaskPreviewModal
          task={task}
          open={previewOpen}
          onClose={() => setPreviewOpen(false)}
        />
      )}
    </article>
  );
}
