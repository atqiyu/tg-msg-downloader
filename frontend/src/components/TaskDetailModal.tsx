import { AlertCircle, Square } from "lucide-react";
import { useApp } from "../AppContext";
import { formatDateTime } from "../format";
import { Modal } from "./Modal";
import { StatusPill, TaskOptions, TaskProgressBlock } from "./TaskCard";
import { TaskResultView } from "./TaskResult";

export function TaskDetailModal() {
  const { tasks, detailTaskId, closeTask, cancelTask } = useApp();
  const task = detailTaskId
    ? tasks.find((item) => item.id === detailTaskId) ?? null
    : null;

  if (!detailTaskId) return null;

  if (!task) {
    return (
      <Modal open onClose={closeTask} title="下载详情" size="md">
        <div className="empty-inline">找不到该任务，可能已被清理。</div>
      </Modal>
    );
  }

  const active = task.status === "queued" || task.status === "running";

  return (
    <Modal
      open
      onClose={closeTask}
      size="xl"
      title={
        <div className="detail-title-row">
          <StatusPill status={task.status} />
          <span>下载详情</span>
        </div>
      }
      subtitle={
        <div className="detail-subtitle-row">
          <span className="task-target">{task.request.target}</span>
          <TaskOptions task={task} />
          <span className="task-time">创建于 {formatDateTime(task.created_at)}</span>
        </div>
      }
      footer={
        <>
          {active && (
            <button
              type="button"
              className="btn btn-ghost"
              onClick={() => void cancelTask(task.id)}
              disabled={task.cancel_requested}
            >
              <Square size={13} />
              {task.cancel_requested ? "正在取消…" : "取消任务"}
            </button>
          )}
          <button type="button" className="btn btn-secondary" onClick={closeTask}>
            关闭
          </button>
        </>
      }
    >
      <div className="detail-body">
        {active && (
          <div className="detail-progress-card">
            <TaskProgressBlock task={task} />
          </div>
        )}

        {task.status === "failed" && (
          <div className="task-error">
            <AlertCircle size={16} />
            <span>{task.error || "下载失败"}</span>
          </div>
        )}

        {task.status === "cancelled" && (
          <div className="empty-inline">任务已取消，未完成的临时文件可能保留在输出目录中。</div>
        )}

        {task.status === "completed" && task.result && (
          <TaskResultView task={task} variant="detail" />
        )}

        {task.logs.length > 0 && (
          <details className="log-details detail-logs" open={task.status === "failed"}>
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
    </Modal>
  );
}
