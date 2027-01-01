import { useEffect, useState, type FormEvent } from "react";
import { Link, useNavigate } from "react-router-dom";
import {
  AlertCircle,
  ArrowRight,
  CheckCircle2,
  ClipboardPaste,
  Download,
  ExternalLink,
  FileText,
  Film,
  FolderOpen,
  Images,
  Link2,
  Loader2,
  MessageSquareText,
  MessagesSquare,
  ShieldCheck,
  Sparkles,
  Zap,
} from "lucide-react";
import { api } from "../api";
import { getAndroidBridge } from "../android";
import { useApp } from "../AppContext";
import type { DownloadRequest } from "../types";
import { TaskCard } from "../components/TaskCard";

type InputMode = "link" | "chat";

/** Android share sheet passes a t.me link via ?target=...; prefill the input. */
function readSharedTarget(): string {
  try {
    return (new URLSearchParams(window.location.search).get("target") || "").trim();
  } catch {
    return "";
  }
}

function clearSharedTargetQuery(): void {
  try {
    const url = new URL(window.location.href);
    if (!url.searchParams.has("target")) return;
    url.searchParams.delete("target");
    window.history.replaceState(
      window.history.state,
      "",
      url.pathname + (url.search ? url.search : "") + url.hash,
    );
  } catch {
    // ignore malformed URLs
  }
}

export function DownloadPage() {
  const { status, tasks, submitDownload } = useApp();
  const androidBridge = getAndroidBridge();
  const navigate = useNavigate();
  const [mode, setMode] = useState<InputMode>("link");
  const [target, setTarget] = useState(() => readSharedTarget());

  useEffect(() => {
    clearSharedTargetQuery();
  }, []);
  const [chat, setChat] = useState("");
  const [messageId, setMessageId] = useState("");
  const [quality, setQuality] = useState("");
  const [album, setAlbum] = useState(true);
  const [comments, setComments] = useState(false);
  const [noMedia, setNoMedia] = useState(false);
  const [commentsLimit, setCommentsLimit] = useState("");
  const [submitting, setSubmitting] = useState(false);
  const [openingLink, setOpeningLink] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const activeTasks = tasks.filter(
    (task) => task.status === "queued" || task.status === "running",
  );
  const recentTasks = tasks.filter(
    (task) => task.status !== "queued" && task.status !== "running",
  );

  const pasteFromClipboard = async () => {
    try {
      const text = await navigator.clipboard.readText();
      if (text) setTarget(text.trim());
    } catch {
      setError("无法读取剪贴板，请手动粘贴消息链接");
    }
  };

  const openLinkInChat = async () => {
    const raw = target.trim();
    setError(null);
    if (!raw) {
      setError("请输入 Telegram 消息链接，例如 https://t.me/channel_name/123");
      return;
    }
    setOpeningLink(true);
    try {
      const resolved = await api.resolveLink(raw);
      navigate(
        `/chats/${encodeURIComponent(String(resolved.chat.id))}?message_id=${resolved.message_id}`,
        { state: { chat: resolved.chat } },
      );
    } catch (err) {
      setError(err instanceof Error ? err.message : "无法打开该消息链接");
    } finally {
      setOpeningLink(false);
    }
  };

  const handleSubmit = async (event: FormEvent) => {
    event.preventDefault();
    setError(null);
    const payload: DownloadRequest = {
      album,
      comments,
      no_media: noMedia,
      quality: noMedia ? null : quality || null,
    };
    if (mode === "link") {
      const raw = target.trim();
      if (!raw) {
        setError("请输入 Telegram 消息链接，例如 https://t.me/channel_name/123");
        return;
      }
      payload.target = raw;
    } else {
      const chatValue = chat.trim();
      if (!chatValue) {
        setError("请输入聊天用户名、@用户名 或聊天 ID");
        return;
      }
      if (!/^\d+$/.test(messageId.trim()) || Number(messageId.trim()) <= 0) {
        setError("消息 ID 必须是正整数");
        return;
      }
      payload.chat = chatValue;
      payload.message_id = Number(messageId.trim());
    }
    if (comments && commentsLimit.trim() !== "") {
      const limit = Number(commentsLimit);
      if (!Number.isInteger(limit) || limit < 0) {
        setError("评论上限应为不小于 0 的整数（0 表示不限制）");
        return;
      }
      payload.comments_limit = limit;
    }

    setSubmitting(true);
    try {
      await submitDownload(payload);
      if (mode === "link") setTarget("");
      else setMessageId("");
    } catch (err) {
      setError(err instanceof Error ? err.message : "创建下载任务失败");
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <div className="page">
      <header className="page-header">
        <div>
          <div className="page-kicker">DOWNLOAD</div>
          <h1>下载消息</h1>
          <p>粘贴 Telegram 消息链接，或指定聊天与消息 ID，把文本、媒体和元数据带到本地。</p>
        </div>
        <div className="header-chips">
          <span
            className="header-chip"
            title={
              androidBridge
                ? "下载完成后自动导出到系统媒体库：图片 → Pictures/tgmsgdown/<聊天名>/<消息ID>，视频 → Movies/tgmsgdown/<聊天名>/<消息ID>，其他文件 → Download/tgmsgdown/<聊天名>/<消息ID>"
                : status.config.output_dir_resolved
            }
          >
            <FolderOpen size={14} />
            <span className="header-chip-text">
              {androidBridge
                ? "自动导出到系统相册 / 下载"
                : status.config.output_dir_resolved}
            </span>
          </span>
          <span className={`header-chip ${status.config.proxy_enabled ? "chip-accent" : ""}`}>
            <ShieldCheck size={14} />
            {status.config.proxy_enabled ? "代理已启用" : "直连模式"}
          </span>
        </div>
      </header>

      <section className="download-hero">
        <div className="hero-glow" />
        <div className="hero-top">
          <div className="hero-badge">
            <Sparkles size={14} />
            快速下载
          </div>
          <h2>想保存哪一条消息？</h2>
          <p>
            支持公开频道、私有频道、群组和私聊。目标消息属于媒体组相册时会自动下载整组内容，
            视频可选择画质，也可以同时导出评论。
          </p>
        </div>

        <form className="download-form" onSubmit={handleSubmit}>
          <div className="segmented" role="tablist" aria-label="输入方式">
            <button
              type="button"
              role="tab"
              aria-selected={mode === "link"}
              className={mode === "link" ? "active" : ""}
              onClick={() => {
                setMode("link");
                setError(null);
              }}
            >
              <Link2 size={15} />
              消息链接
            </button>
            <button
              type="button"
              role="tab"
              aria-selected={mode === "chat"}
              className={mode === "chat" ? "active" : ""}
              onClick={() => {
                setMode("chat");
                setError(null);
              }}
            >
              <MessagesSquare size={15} />
              聊天 + 消息 ID
            </button>
          </div>

          {mode === "link" ? (
            <div className="input-with-icon hero-input">
              <Link2 size={18} />
              <input
                className="input input-lg"
                value={target}
                onChange={(event) => setTarget(event.target.value)}
                placeholder="https://t.me/channel_name/123 或 https://t.me/c/1234567890/123"
                spellCheck={false}
                autoComplete="off"
              />
              <button
                type="button"
                className="input-action input-action-text"
                onClick={() => void pasteFromClipboard()}
                title="从剪贴板粘贴"
              >
                <ClipboardPaste size={15} />
                粘贴
              </button>
            </div>
          ) : (
            <div className="hero-input-split">
              <div className="input-with-icon hero-input">
                <MessagesSquare size={18} />
                <input
                  className="input input-lg"
                  value={chat}
                  onChange={(event) => setChat(event.target.value)}
                  placeholder="@channel_name 或 -1001234567890"
                  spellCheck={false}
                  autoComplete="off"
                />
              </div>
              <div className="input-with-icon hero-input msg-id-input">
                <MessageSquareText size={18} />
                <input
                  className="input input-lg"
                  value={messageId}
                  onChange={(event) =>
                    setMessageId(event.target.value.replace(/[^\d]/g, ""))
                  }
                  placeholder="消息 ID，例如 8392"
                  inputMode="numeric"
                  autoComplete="off"
                />
              </div>
            </div>
          )}

          <div className="form-options">
            <label className="inline-field quality-field">
              <span className="inline-label">
                <Film size={14} />
                视频画质
              </span>
              <select
                className="select select-sm"
                value={quality}
                onChange={(event) => setQuality(event.target.value)}
                disabled={noMedia}
              >
                <option value="">原始画质</option>
                <option value="1080p">1080p</option>
                <option value="720p">720p</option>
                <option value="480p">480p</option>
                <option value="worst">最低画质</option>
              </select>
            </label>

            <div className="chip-toggles">
              <button
                type="button"
                className={`chip-toggle ${album ? "active" : ""}`}
                onClick={() => setAlbum((value) => !value)}
                aria-pressed={album}
                title="消息属于媒体组（相册）时自动下载整组；关闭后只下载链接/ID 对应的单条消息"
              >
                <Images size={15} />
                自动下载相册
              </button>
              <button
                type="button"
                className={`chip-toggle ${comments ? "active" : ""}`}
                onClick={() => setComments((value) => !value)}
                aria-pressed={comments}
              >
                <MessageSquareText size={15} />
                导出评论
              </button>
              <button
                type="button"
                className={`chip-toggle ${noMedia ? "active" : ""}`}
                onClick={() => setNoMedia((value) => !value)}
                aria-pressed={noMedia}
              >
                <FileText size={15} />
                仅元数据
              </button>
            </div>

            {comments && (
              <label className="inline-field limit-field">
                <span className="inline-label">评论上限</span>
                <input
                  className="input input-sm"
                  type="number"
                  min={0}
                  value={commentsLimit}
                  onChange={(event) => setCommentsLimit(event.target.value)}
                  placeholder={String(status.config.comments_limit)}
                />
              </label>
            )}
          </div>

          {error && (
            <div className="auth-alert auth-alert-error" role="alert">
              <AlertCircle size={17} />
              <div className="auth-alert-body">
                <div className="auth-alert-text">{error}</div>
              </div>
            </div>
          )}

          <div className="form-submit-row">
            <div className="form-hint">
              <Zap size={14} />
              {status.config.connections > 0
                ? `${status.config.connections} 条连接并行下载 · cryptg 加速`
                : "Telethon 单连接下载 · cryptg 加速"}
            </div>
            <div className="form-submit-actions">
              {mode === "link" && (
                <button
                  type="button"
                  className="btn btn-secondary btn-lg"
                  onClick={() => void openLinkInChat()}
                  disabled={openingLink || submitting || !target.trim()}
                  title="打开对应聊天并定位到这条消息，可上下滚动浏览前后消息"
                >
                  {openingLink ? (
                    <Loader2 size={18} className="spin" />
                  ) : (
                    <ExternalLink size={18} />
                  )}
                  {openingLink ? "正在打开…" : "打开消息位置"}
                </button>
              )}
              <button
                type="submit"
                className="btn btn-primary btn-lg"
                disabled={submitting || openingLink}
              >
                {submitting ? (
                  <Loader2 size={18} className="spin" />
                ) : (
                  <Download size={18} />
                )}
                {submitting ? "正在创建任务…" : "开始下载"}
              </button>
            </div>
          </div>
        </form>
      </section>

      {activeTasks.length > 0 && (
        <section className="section">
          <div className="section-head">
            <div>
              <h2>
                正在下载
                <span className="count-badge">{activeTasks.length}</span>
              </h2>
              <p>进度通过实时连接推送到页面，可以随时取消任务。</p>
            </div>
          </div>
          <div className="task-list">
            {activeTasks.map((task) => (
              <TaskCard key={task.id} task={task} />
            ))}
          </div>
        </section>
      )}

      {recentTasks.length > 0 ? (
        <section className="section">
          <div className="section-head">
            <div>
              <h2>最近任务</h2>
              <p>查看最近的下载结果、失败原因，预览媒体或打开文件。</p>
            </div>
            <Link to="/history" className="btn btn-ghost btn-sm">
              全部记录
              <ArrowRight size={14} />
            </Link>
          </div>
          <div className="task-list">
            {recentTasks.slice(0, 3).map((task) => (
              <TaskCard key={task.id} task={task} />
            ))}
          </div>
        </section>
      ) : (
        activeTasks.length === 0 && (
          <section className="section">
            <div className="feature-grid">
              <button
                type="button"
                className="feature-card feature-card-action"
                onClick={() => navigate("/chats")}
              >
                <div className="feature-card-icon">
                  <MessagesSquare size={22} />
                </div>
                <div className="feature-card-title">从聊天列表开始</div>
                <div className="feature-card-text">
                  分页浏览账号内的频道、群组和私聊，按时间查看消息并一键下载。
                </div>
                <span className="feature-card-link">
                  打开聊天浏览
                  <ArrowRight size={14} />
                </span>
              </button>
              <div className="feature-card">
                <div className="feature-card-icon">
                  <Film size={22} />
                </div>
                <div className="feature-card-title">多画质视频</div>
                <div className="feature-card-text">
                  原始文件之外，还能选择 1080p / 720p / 480p 等 Telegram 提供的备用版本。
                </div>
                <span className="feature-card-link muted">
                  <CheckCircle2 size={14} />
                  优先 H.264 兼容性
                </span>
              </div>
              <div className="feature-card">
                <div className="feature-card-icon">
                  <Images size={22} />
                </div>
                <div className="feature-card-title">相册与评论</div>
                <div className="feature-card-text">
                  下载链接或消息 ID 时自动识别媒体组并保存同组全部内容，也可导出频道评论和可读文本。
                </div>
                <span className="feature-card-link muted">
                  <CheckCircle2 size={14} />
                  JSON + TXT 双格式
                </span>
              </div>
            </div>
          </section>
        )
      )}
    </div>
  );
}
