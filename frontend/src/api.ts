import type {
  AppStatus,
  AuthResult,
  ChatListResponse,
  ConfigUpdate,
  DownloadRequest,
  HistoryDeleteResult,
  MessagesAroundResponse,
  MessagesNewerResponse,
  MessagesResponse,
  PublicConfig,
  ResolveLinkResponse,
  Task,
} from "./types";

export class ApiError extends Error {
  status: number;

  constructor(message: string, status: number) {
    super(message);
    this.name = "ApiError";
    this.status = status;
  }
}

function extractDetail(payload: unknown): string | null {
  if (!payload || typeof payload !== "object") return null;
  const detail = (payload as { detail?: unknown }).detail;
  if (typeof detail === "string") return detail;
  if (Array.isArray(detail)) {
    const messages = detail
      .map((item) => {
        if (item && typeof item === "object" && "msg" in item) {
          return String((item as { msg: unknown }).msg);
        }
        return String(item);
      })
      .filter(Boolean);
    return messages.length ? messages.join("；") : null;
  }
  return null;
}

async function request<T>(path: string, options: RequestInit = {}): Promise<T> {
  const headers = new Headers(options.headers);
  if (options.body && !headers.has("Content-Type")) {
    headers.set("Content-Type", "application/json");
  }
  // 本地 token 鉴权模式下用于防跨站写请求；桌面无 token 时无副作用。
  headers.set("X-Requested-With", "tgmsg-web");
  let response: Response;
  try {
    response = await fetch(path, { ...options, headers });
  } catch {
    throw new ApiError("无法连接本地服务，请确认 tgmsg-web 仍在运行。", 0);
  }
  let payload: unknown = null;
  const text = await response.text();
  if (text) {
    try {
      payload = JSON.parse(text);
    } catch {
      payload = null;
    }
  }
  if (!response.ok) {
    const message =
      extractDetail(payload) || `请求失败（HTTP ${response.status}）`;
    throw new ApiError(message, response.status);
  }
  return payload as T;
}

function jsonBody(value: unknown): string {
  return JSON.stringify(value);
}

export const api = {
  status: () => request<AppStatus>("/api/status"),

  config: () =>
    request<{ config: PublicConfig }>("/api/config").then((r) => r.config),

  updateConfig: (changes: ConfigUpdate) =>
    request<{ config: PublicConfig }>("/api/config", {
      method: "PUT",
      body: jsonBody(changes),
    }).then((r) => r.config),

  sendCode: (phone: string) =>
    request<AuthResult>("/api/auth/send-code", {
      method: "POST",
      body: jsonBody({ phone }),
    }),

  verifyCode: (code: string) =>
    request<AuthResult>("/api/auth/verify-code", {
      method: "POST",
      body: jsonBody({ code }),
    }),

  verifyPassword: (password: string) =>
    request<AuthResult>("/api/auth/verify-password", {
      method: "POST",
      body: jsonBody({ password }),
    }),

  logout: () =>
    request<AppStatus & { remote_logout?: boolean }>("/api/auth/logout", {
      method: "POST",
    }),

  chats: (params: {
    keyword?: string;
    type?: string | null;
    page?: number;
    pageSize?: number;
    includeArchived?: boolean;
    refresh?: boolean;
  }) => {
    const query = new URLSearchParams();
    if (params.keyword) query.set("keyword", params.keyword);
    if (params.type) query.set("type", params.type);
    query.set("page", String(params.page ?? 1));
    query.set("page_size", String(params.pageSize ?? 20));
    query.set("include_archived", params.includeArchived === false ? "false" : "true");
    if (params.refresh) query.set("refresh", "true");
    return request<ChatListResponse>(`/api/chats?${query.toString()}`);
  },

  messages: (chatId: string | number, offsetId = 0, limit = 20) => {
    const query = new URLSearchParams({
      offset_id: String(offsetId),
      limit: String(limit),
    });
    return request<MessagesResponse>(
      `/api/chats/${encodeURIComponent(String(chatId))}/messages?${query.toString()}`,
    );
  },

  messagesAround: (
    chatId: string | number,
    params: { messageId?: number | null; date?: string | null; limit?: number },
  ) => {
    const query = new URLSearchParams();
    if (params.messageId != null) {
      query.set("message_id", String(params.messageId));
    }
    if (params.date) query.set("date", params.date);
    query.set("limit", String(params.limit ?? 20));
    return request<MessagesAroundResponse>(
      `/api/chats/${encodeURIComponent(String(chatId))}/messages/around?${query.toString()}`,
    );
  },

  messagesNewer: (chatId: string | number, afterId: number, limit = 20) => {
    const query = new URLSearchParams({
      after_id: String(afterId),
      limit: String(limit),
    });
    return request<MessagesNewerResponse>(
      `/api/chats/${encodeURIComponent(String(chatId))}/messages/newer?${query.toString()}`,
    );
  },

  resolveLink: (target: string) =>
    request<ResolveLinkResponse>("/api/resolve-link", {
      method: "POST",
      body: jsonBody({ target }),
    }),

  createDownload: (payload: DownloadRequest) =>
    request<Task>("/api/downloads", {
      method: "POST",
      body: jsonBody(payload),
    }),

  tasks: (limit = 0) =>
    request<{ tasks: Task[] }>(`/api/tasks?limit=${limit}`).then((r) => r.tasks),

  deleteHistory: (taskIds: string[], deleteFiles: boolean) =>
    request<HistoryDeleteResult>("/api/history/delete", {
      method: "POST",
      body: jsonBody({ task_ids: taskIds, delete_files: deleteFiles }),
    }),

  importHistory: (payload: unknown, mode: "merge" | "replace" = "merge") =>
    request<{
      mode: string;
      imported: number;
      duplicates: number;
      skipped: number;
      total: number;
    }>(`/api/history/import?mode=${mode}`, {
      method: "POST",
      body: jsonBody(payload),
    }),

  task: (id: string) => request<Task>(`/api/tasks/${encodeURIComponent(id)}`),

  cancelTask: (id: string) =>
    request<Task>(`/api/tasks/${encodeURIComponent(id)}`, {
      method: "DELETE",
    }),

  subscribeTask: (
    id: string,
    onTask: (task: Task) => void,
    onError?: () => void,
  ): (() => void) => {
    const source = new EventSource(
      `/api/tasks/${encodeURIComponent(id)}/events`,
    );
    let finished = false;
    source.onmessage = (event) => {
      try {
        const task = JSON.parse(event.data) as Task;
        onTask(task);
        if (task.status === "completed" || task.status === "failed" || task.status === "cancelled") {
          finished = true;
          source.close();
        }
      } catch {
        // 忽略无法解析的心跳/脏数据
      }
    };
    source.onerror = () => {
      if (finished) return;
      source.close();
      onError?.();
    };
    return () => {
      finished = true;
      source.close();
    };
  },
};
