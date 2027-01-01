import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useRef,
  useState,
  type ReactNode,
} from "react";
import { api } from "./api";
import type { AppStatus, DownloadRequest, Task } from "./types";

export type ToastTone = "success" | "error" | "info" | "warning";

export interface ToastItem {
  id: string;
  message: string;
  tone: ToastTone;
}

const TERMINAL = new Set(["completed", "failed", "cancelled"]);

interface AppContextValue {
  status: AppStatus;
  refreshStatus: () => Promise<AppStatus>;
  tasks: Task[];
  refreshTasks: () => Promise<void>;
  submitDownload: (payload: DownloadRequest) => Promise<Task>;
  cancelTask: (id: string) => Promise<void>;
  logout: () => Promise<void>;
  notify: (message: string, tone?: ToastTone) => void;
  toasts: ToastItem[];
  dismissToast: (id: string) => void;
  detailTaskId: string | null;
  openTask: (id: string) => void;
  closeTask: () => void;
}

const AppContext = createContext<AppContextValue | null>(null);

interface AppProviderProps {
  status: AppStatus;
  refreshStatus: () => Promise<AppStatus>;
  children: ReactNode;
}

export function AppProvider({ status, refreshStatus, children }: AppProviderProps) {
  const [tasks, setTasks] = useState<Task[]>([]);
  const [toasts, setToasts] = useState<ToastItem[]>([]);
  const [detailTaskId, setDetailTaskId] = useState<string | null>(null);

  const subsRef = useRef<Map<string, () => void>>(new Map());
  const notifiedRef = useRef<Set<string>>(new Set());
  const exportWatchRef = useRef<Set<string>>(new Set());
  const toastSeq = useRef(0);

  const dismissToast = useCallback((id: string) => {
    setToasts((prev) => prev.filter((item) => item.id !== id));
  }, []);

  const notify = useCallback(
    (message: string, tone: ToastTone = "info") => {
      toastSeq.current += 1;
      const id = `toast-${Date.now()}-${toastSeq.current}`;
      setToasts((prev) => [...prev.slice(-4), { id, message, tone }]);
      window.setTimeout(
        () => dismissToast(id),
        tone === "error" ? 6500 : 4200,
      );
    },
    [dismissToast],
  );

  const upsertTask = useCallback((task: Task) => {
    setTasks((prev) => {
      const index = prev.findIndex((item) => item.id === task.id);
      if (index === -1) return [task, ...prev];
      const next = prev.slice();
      next[index] = task;
      return next;
    });
  }, []);

  const watchExported = useCallback(
    (taskId: string) => {
      if (exportWatchRef.current.has(taskId)) return;
      exportWatchRef.current.add(taskId);
      const deadline = Date.now() + 20000;
      const tick = async () => {
        if (!exportWatchRef.current.has(taskId)) return;
        let latest: Task;
        try {
          latest = await api.task(taskId);
        } catch {
          exportWatchRef.current.delete(taskId);
          return;
        }
        upsertTask(latest);
        const media = (latest.result?.artifacts ?? []).filter(
          (artifact) => artifact.kind === "media",
        );
        const finished =
          latest.status !== "completed" ||
          media.length === 0 ||
          media.every((artifact) => artifact.exported) ||
          Date.now() >= deadline;
        if (finished) {
          exportWatchRef.current.delete(taskId);
          return;
        }
        window.setTimeout(() => void tick(), 1200);
      };
      window.setTimeout(() => void tick(), 1200);
    },
    [upsertTask],
  );

  const applyTaskUpdate = useCallback(
    (task: Task, announce = true) => {
      upsertTask(task);
      if (!TERMINAL.has(task.status) || !announce) return;
      if (notifiedRef.current.has(task.id)) return;
      notifiedRef.current.add(task.id);
      if (task.status === "completed") {
        const title = task.result?.chat_title || task.request.target;
        const messageId = task.result?.message_id ?? task.request.message_id;
        notify(`「${title}」消息 ${messageId} 下载完成`, "success");
        watchExported(task.id);
      } else if (task.status === "failed") {
        notify(`下载失败：${task.error || "未知错误"}`, "error");
      } else if (task.status === "cancelled") {
        notify("任务已取消", "warning");
      }
    },
    [notify, upsertTask, watchExported],
  );

  const watchTask = useCallback(
    (task: Task) => {
      if (TERMINAL.has(task.status) || subsRef.current.has(task.id)) return;
      let stopped = false;
      let closeSse: (() => void) | null = null;
      let pollTimer: number | null = null;

      const cleanup = () => {
        stopped = true;
        closeSse?.();
        closeSse = null;
        if (pollTimer !== null) window.clearTimeout(pollTimer);
        pollTimer = null;
        subsRef.current.delete(task.id);
      };

      const poll = async () => {
        if (stopped) return;
        try {
          const latest = await api.task(task.id);
          applyTaskUpdate(latest);
          if (TERMINAL.has(latest.status)) {
            cleanup();
            return;
          }
        } catch {
          cleanup();
          return;
        }
        if (!stopped) {
          pollTimer = window.setTimeout(() => void poll(), 1000);
        }
      };

      closeSse = api.subscribeTask(
        task.id,
        (updated) => {
          applyTaskUpdate(updated);
          if (TERMINAL.has(updated.status)) cleanup();
        },
        () => {
          // SSE 断开时退回轮询，保证进度仍能更新
          closeSse?.();
          closeSse = null;
          if (!stopped) void poll();
        },
      );
      subsRef.current.set(task.id, cleanup);
    },
    [applyTaskUpdate],
  );

  const refreshTasks = useCallback(async () => {
    try {
      const list = await api.tasks(60);
      setTasks(list);
      for (const task of list) {
        if (!TERMINAL.has(task.status)) watchTask(task);
      }
    } catch (err) {
      notify(err instanceof Error ? err.message : "读取下载记录失败", "error");
    }
  }, [notify, watchTask]);

  useEffect(() => {
    void refreshTasks();
    return () => {
      for (const cleanup of Array.from(subsRef.current.values())) cleanup();
      subsRef.current.clear();
      exportWatchRef.current.clear();
    };
    // 仅在挂载时加载一次历史任务
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const submitDownload = useCallback(
    async (payload: DownloadRequest): Promise<Task> => {
      const task = await api.createDownload(payload);
      notifiedRef.current.delete(task.id);
      upsertTask(task);
      notify("已加入下载队列", "info");
      watchTask(task);
      return task;
    },
    [notify, upsertTask, watchTask],
  );

  const cancelTask = useCallback(
    async (id: string) => {
      try {
        const task = await api.cancelTask(id);
        upsertTask(task);
      } catch (err) {
        notify(err instanceof Error ? err.message : "取消任务失败", "error");
      }
    },
    [notify, upsertTask],
  );

  const logout = useCallback(async () => {
    for (const cleanup of Array.from(subsRef.current.values())) cleanup();
    subsRef.current.clear();
    exportWatchRef.current.clear();
    try {
      const result = await api.logout();
      if (result.remote_logout === false) {
        notify(
          "本地登录已清除，但 Telegram 远端注销失败，请在 Telegram 的「设备」中手动移除该会话。",
          "warning",
        );
      }
    } finally {
      setTasks([]);
      setDetailTaskId(null);
      try {
        await refreshStatus();
      } catch {
        // refreshStatus 的错误由上层展示
      }
    }
  }, [notify, refreshStatus]);

  const openTask = useCallback((id: string) => setDetailTaskId(id), []);
  const closeTask = useCallback(() => setDetailTaskId(null), []);

  const value = useMemo<AppContextValue>(
    () => ({
      status,
      refreshStatus,
      tasks,
      refreshTasks,
      submitDownload,
      cancelTask,
      logout,
      notify,
      toasts,
      dismissToast,
      detailTaskId,
      openTask,
      closeTask,
    }),
    [
      status,
      refreshStatus,
      tasks,
      refreshTasks,
      submitDownload,
      cancelTask,
      logout,
      notify,
      toasts,
      dismissToast,
      detailTaskId,
      openTask,
      closeTask,
    ],
  );

  return <AppContext.Provider value={value}>{children}</AppContext.Provider>;
}

export function useApp(): AppContextValue {
  const context = useContext(AppContext);
  if (!context) {
    throw new Error("useApp 必须在 AppProvider 内使用");
  }
  return context;
}
