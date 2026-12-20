import { useEffect, useState, type FormEvent } from "react";
import { useNavigate } from "react-router-dom";
import {
  AlertCircle,
  Download,
  EyeOff,
  Film,
  FileText,
  Images,
  Loader2,
  MessageSquareText,
} from "lucide-react";
import { useApp } from "../AppContext";
import type { DownloadRequest, MessageItem } from "../types";
import { formatDateTime } from "../format";
import { Modal } from "./Modal";

interface DownloadOptionsDialogProps {
  open: boolean;
  onClose: () => void;
  chatId: string | number;
  chatTitle: string;
  message: MessageItem | null;
  defaultAlbum?: boolean;
  albumSize?: number;
}

export function DownloadOptionsDialog({
  open,
  onClose,
  chatId,
  chatTitle,
  message,
  defaultAlbum = true,
  albumSize,
}: DownloadOptionsDialogProps) {
  const { submitDownload, status } = useApp();
  const navigate = useNavigate();
  const [quality, setQuality] = useState("");
  const [album, setAlbum] = useState(false);
  const [comments, setComments] = useState(false);
  const [noMedia, setNoMedia] = useState(false);
  const [commentsLimit, setCommentsLimit] = useState("");
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const hasAlbum = Boolean(message?.grouped_id);

  useEffect(() => {
    if (!open) return;
    setQuality("");
    setAlbum(Boolean(hasAlbum && defaultAlbum));
    setComments(false);
    setNoMedia(false);
    setCommentsLimit("");
    setSubmitting(false);
    setError(null);
  }, [open, message?.id, defaultAlbum, hasAlbum]);

  const isVideo = message?.media_type === "video" || message?.media_type === "video_note";
  const hasComments = Boolean(message?.comments_enabled);

  const handleSubmit = async (event: FormEvent) => {
    event.preventDefault();
    if (!message) return;
    setError(null);
    const payload: DownloadRequest = {
      chat: String(chatId),
      message_id: message.id,
      album: album && hasAlbum,
      comments: comments && hasComments,
      no_media: noMedia,
      quality: noMedia ? null : quality || null,
    };
    if (comments && hasComments && commentsLimit.trim() !== "") {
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
      onClose();
      navigate("/");
    } catch (err) {
      setError(err instanceof Error ? err.message : "创建下载任务失败");
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <Modal
      open={open}
      onClose={() => !submitting && onClose()}
      title={album && hasAlbum ? "下载这个相册" : "下载这条消息"}
      subtitle={`${chatTitle} · ${
        albumSize && albumSize > 1 ? `相册共 ${albumSize} 项 · ` : ""
      }消息 ${message?.id ?? ""}`}
      size="md"
      footer={
        <>
          <button type="button" className="btn btn-ghost" onClick={onClose} disabled={submitting}>
            取消
          </button>
          <button
            type="submit"
            form="message-download-form"
            className="btn btn-primary"
            disabled={submitting || !message}
          >
            {submitting ? <Loader2 size={16} className="spin" /> : <Download size={16} />}
            {submitting ? "正在创建任务…" : "开始下载"}
          </button>
        </>
      }
    >
      <form id="message-download-form" className="download-options-form" onSubmit={handleSubmit}>
        {message && (
          <div className="dialog-message-preview">
            <div className="dialog-message-meta">
              <span className={`media-badge media-${message.media_type}`}>{message.media_label}</span>
              <span className="dialog-sender">{message.sender || "未知发送者"}</span>
              <span className="dialog-time">{formatDateTime(message.date)}</span>
            </div>
            <div className="dialog-message-text">
              {message.text || "（无文本内容）"}
            </div>
          </div>
        )}

        {error && (
          <div className="auth-alert auth-alert-error" role="alert">
            <AlertCircle size={16} />
            <div className="auth-alert-body">
              <div className="auth-alert-text">{error}</div>
            </div>
          </div>
        )}

        <label className="field">
          <span className="field-label">视频画质</span>
          <select
            className="select"
            value={quality}
            onChange={(event) => setQuality(event.target.value)}
            disabled={noMedia}
          >
            <option value="">原始画质（下载主文件，推荐）</option>
            <option value="1080p">1080p</option>
            <option value="720p">720p</option>
            <option value="480p">480p</option>
            <option value="worst">最低画质（体积最小）</option>
          </select>
          <span className="field-hint">
            {isVideo
              ? "使用 Telegram 提供的多画质版本（alt_documents），同一分辨率优先 H.264；非主版本会在文件名后追加画质后缀。"
              : "仅对视频消息生效；非视频消息会自动忽略该选项。"}
          </span>
        </label>

        <div className="option-toggle-list">
          <label className={`option-toggle ${!hasAlbum ? "disabled" : ""}`}>
            <input
              type="checkbox"
              checked={album && hasAlbum}
              onChange={(event) => setAlbum(event.target.checked)}
              disabled={!hasAlbum || noMedia}
            />
            <span className="toggle-icon">
              <Images size={17} />
            </span>
            <span className="toggle-text">
              <span className="toggle-title">下载同组相册（默认开启）</span>
              <span className="toggle-desc">
                {hasAlbum
                  ? "自动一并下载同一媒体组（grouped_id）中的全部消息；取消勾选则只下载当前消息"
                  : "该消息不属于媒体组相册"}
              </span>
            </span>
          </label>

          <label className={`option-toggle ${!hasComments ? "disabled" : ""}`}>
            <input
              type="checkbox"
              checked={comments && hasComments}
              onChange={(event) => setComments(event.target.checked)}
              disabled={!hasComments}
            />
            <span className="toggle-icon">
              <MessageSquareText size={17} />
            </span>
            <span className="toggle-text">
              <span className="toggle-title">同时导出评论</span>
              <span className="toggle-desc">
                {hasComments
                  ? status.config.comments_limit === 0
                    ? "默认不限制评论条数（JSON + TXT）"
                    : `默认最多保存 ${status.config.comments_limit} 条评论（JSON + TXT）`
                  : "该消息未开启评论区或不是频道帖子"}
              </span>
            </span>
          </label>

          {comments && hasComments && (
            <div className="toggle-subfield">
              <label className="field">
                <span className="field-label">评论上限</span>
                <input
                  className="input"
                  type="number"
                  min={0}
                  value={commentsLimit}
                  onChange={(event) => setCommentsLimit(event.target.value)}
                  placeholder={String(status.config.comments_limit)}
                />
                <span className="field-hint">留空使用默认值；0 表示不限制。</span>
              </label>
            </div>
          )}

          <label className="option-toggle">
            <input
              type="checkbox"
              checked={noMedia}
              onChange={(event) => setNoMedia(event.target.checked)}
            />
            <span className="toggle-icon">
              {noMedia ? <EyeOff size={17} /> : <FileText size={17} />}
            </span>
            <span className="toggle-text">
              <span className="toggle-title">仅保存文本与元数据</span>
              <span className="toggle-desc">
                {hasAlbum && album
                  ? "不下载媒体文件，只生成同组消息的 message.json / message.txt / album.json / album.txt"
                  : "不下载媒体文件，只生成 message.json / message.txt"}
              </span>
            </span>
          </label>
        </div>

        {isVideo && !noMedia && (
          <div className="dialog-tip">
            <Film size={14} />
            不指定画质时下载原始主文件；选择 720p 等画质可显著减小文件体积。
          </div>
        )}
      </form>
    </Modal>
  );
}
