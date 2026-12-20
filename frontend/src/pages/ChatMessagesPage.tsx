import { useEffect, useRef, useState } from "react";
import { useLocation, useNavigate, useParams } from "react-router-dom";
import {
  AlertCircle,
  Archive,
  ArrowLeft,
  ChevronLeft,
  ChevronRight,
  CircleDot,
  Contact,
  Download,
  Eye,
  FileText,
  Film,
  Forward,
  Gamepad2,
  Image as ImageIcon,
  Images,
  Link2,
  MapPin,
  MessageCircle,
  MessageSquareText,
  Mic,
  Music,
  PlayCircle,
  RefreshCw,
  Reply,
  Smile,
} from "lucide-react";
import { api } from "../api";
import type { ChatInfo, ChatItem, MessageItem, MessagesResponse } from "../types";
import { formatRelative, formatShortDate, formatTime } from "../format";
import { ChatTypeIcon } from "./ChatsPage";
import { ChatAvatar } from "../components/ChatAvatar";
import { DownloadOptionsDialog } from "../components/DownloadOptionsDialog";
import { MessageThumbnail } from "../components/MessageThumbnail";
import { albumItems, groupMessages, type MessageGroup } from "../grouping";

function MediaKindIcon({ type, size = 12 }: { type: string; size?: number }) {
  switch (type) {
    case "photo":
      return <ImageIcon size={size} />;
    case "video":
    case "video_note":
    case "story":
      return <Film size={size} />;
    case "audio":
      return <Music size={size} />;
    case "voice":
      return <Mic size={size} />;
    case "sticker":
    case "gif":
      return <Smile size={size} />;
    case "document":
      return <FileText size={size} />;
    case "webpage":
      return <Link2 size={size} />;
    case "contact":
      return <Contact size={size} />;
    case "location":
      return <MapPin size={size} />;
    case "game":
      return <Gamepad2 size={size} />;
    case "poll":
    case "dice":
      return <CircleDot size={size} />;
    case "video_note_alt":
      return <PlayCircle size={size} />;
    default:
      return <MessageCircle size={size} />;
  }
}

interface LocationState {
  chat?: ChatItem;
}

interface SelectOptions {
  albumByDefault?: boolean;
  albumSize?: number;
}

type SelectMessage = (message: MessageItem, options?: SelectOptions) => void;

function MessageCard({
  message,
  chatId,
  onSelect,
}: {
  message: MessageItem;
  chatId: string | number;
  onSelect: SelectMessage;
}) {
  return (
    <article className="message-card">
      <div className="message-date-col">
        <div className="msg-date">{formatShortDate(message.date)}</div>
        <div className="msg-time">{formatTime(message.date)}</div>
      </div>
      <div className="message-main">
        <div className="message-top">
          <span className={`media-badge media-${message.media_type}`}>
            <MediaKindIcon type={message.media_type} />
            {message.media_label}
          </span>
          {message.grouped_id && (
            <span className="mini-badge">
              <Images size={11} />
              相册
            </span>
          )}
          {message.comments_enabled && (
            <span className="mini-badge">
              <MessageSquareText size={11} />
              有评论
            </span>
          )}
          <span className="message-sender">{message.sender || "未知发送者"}</span>
          <span className="message-id">#{message.id}</span>
        </div>
        <div
          className={`message-content ${message.has_thumbnail ? "has-thumb" : ""}`}
        >
          {message.has_thumbnail && (
            <MessageThumbnail
              chatId={chatId}
              message={message}
              onClick={() => onSelect(message)}
            />
          )}
          {(message.text || !message.has_thumbnail) && (
            <div className={`message-text ${message.text ? "" : "muted"}`}>
              {message.text || "（无文本内容）"}
            </div>
          )}
        </div>
        <div className="message-foot">
          <div className="message-stats">
            {message.views !== null && message.views !== undefined && (
              <span>
                <Eye size={13} />
                {message.views}
              </span>
            )}
            {message.forwards !== null &&
              message.forwards !== undefined &&
              message.forwards > 0 && (
                <span>
                  <Forward size={13} />
                  {message.forwards}
                </span>
              )}
            {message.reply_to_msg_id && (
              <span>
                <Reply size={13} />
                回复 #{message.reply_to_msg_id}
              </span>
            )}
          </div>
          <button
            type="button"
            className="btn btn-sm btn-primary-soft"
            onClick={() => onSelect(message)}
          >
            <Download size={14} />
            下载
          </button>
        </div>
      </div>
    </article>
  );
}

function AlbumCard({
  group,
  chatId,
  onSelect,
}: {
  group: MessageGroup;
  chatId: string | number;
  onSelect: SelectMessage;
}) {
  const messages = albumItems(group.messages);
  const newest = group.messages[0] ?? messages[messages.length - 1];
  const caption = messages
    .map((message) => message.text)
    .filter(Boolean)
    .join("\n\n");
  const sender = messages.find((message) => message.sender)?.sender || "";
  const minId = messages[0].id;
  const maxId = messages[messages.length - 1].id;
  const views =
    group.messages.find(
      (message) => message.views !== null && message.views !== undefined,
    )?.views ?? null;
  const forwards = group.messages.reduce<number | null>((max, message) => {
    if (message.forwards === null || message.forwards === undefined) {
      return max;
    }
    return max === null ? message.forwards : Math.max(max, message.forwards);
  }, null);
  const replyTo =
    group.messages.find((message) => message.reply_to_msg_id)?.reply_to_msg_id ??
    null;
  const commentsEnabled = group.messages.some(
    (message) => message.comments_enabled,
  );
  const downloadTarget = messages.find((message) => message.text) ?? messages[0];
  const columns = messages.length === 2 || messages.length === 4 ? 2 : 3;
  const idLabel = minId === maxId ? `#${minId}` : `#${minId}–#${maxId}`;

  return (
    <article className="message-card message-album-card">
      <div className="message-date-col">
        <div className="msg-date">{formatShortDate(newest.date)}</div>
        <div className="msg-time">{formatTime(newest.date)}</div>
      </div>
      <div className="message-main">
        <div className="message-top">
          <span className="media-badge media-album">
            <Images size={12} />
            相册 · {messages.length} 项
          </span>
          {commentsEnabled && (
            <span className="mini-badge">
              <MessageSquareText size={11} />
              有评论
            </span>
          )}
          <span className="message-sender">{sender || "未知发送者"}</span>
          <span className="message-id">{idLabel}</span>
        </div>
        <div className={`album-grid cols-${columns}`}>
          {messages.map((message) =>
            message.has_thumbnail ? (
              <MessageThumbnail
                key={message.id}
                chatId={chatId}
                message={message}
                onClick={() =>
                  onSelect(message, { albumSize: messages.length })
                }
              />
            ) : (
              <button
                key={message.id}
                type="button"
                className="message-thumb message-thumb-btn is-fallback"
                title="打开下载选项"
                aria-label={`下载消息 ${message.id} 的${message.media_label}`}
                onClick={() =>
                  onSelect(message, { albumSize: messages.length })
                }
              >
                <div className="message-thumb-fallback">
                  <MediaKindIcon type={message.media_type} size={22} />
                  <span>{message.media_label}</span>
                </div>
              </button>
            ),
          )}
        </div>
        {caption && <div className="message-text album-caption">{caption}</div>}
        <div className="message-foot">
          <div className="message-stats">
            {views !== null && views !== undefined && (
              <span>
                <Eye size={13} />
                {views}
              </span>
            )}
            {forwards !== null && forwards !== undefined && forwards > 0 && (
              <span>
                <Forward size={13} />
                {forwards}
              </span>
            )}
            {replyTo && (
              <span>
                <Reply size={13} />
                回复 #{replyTo}
              </span>
            )}
          </div>
          <button
            type="button"
            className="btn btn-sm btn-primary-soft"
            onClick={() =>
              onSelect(downloadTarget, {
                albumByDefault: true,
                albumSize: messages.length,
              })
            }
          >
            <Download size={14} />
            下载相册
          </button>
        </div>
      </div>
    </article>
  );
}

function ChatMessagesView({
  chatId,
  initialChat,
}: {
  chatId: string;
  initialChat: ChatItem | null;
}) {
  const navigate = useNavigate();
  const [cursors, setCursors] = useState<number[]>([0]);
  const [cursorIndex, setCursorIndex] = useState(0);
  const [limit, setLimit] = useState(20);
  const [data, setData] = useState<MessagesResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [selected, setSelected] = useState<{
    message: MessageItem;
    albumByDefault: boolean;
    albumSize?: number;
  } | null>(null);
  const [refreshTick, setRefreshTick] = useState(0);
  const requestSeq = useRef(0);
  const listTopRef = useRef<HTMLDivElement | null>(null);

  const offsetId = cursors[cursorIndex] ?? 0;

  useEffect(() => {
    const seq = ++requestSeq.current;
    setLoading(true);
    setError(null);
    api
      .messages(chatId, offsetId, limit)
      .then((response) => {
        if (seq !== requestSeq.current) return;
        setData(response);
      })
      .catch((err) => {
        if (seq !== requestSeq.current) return;
        setError(err instanceof Error ? err.message : "读取消息失败");
      })
      .finally(() => {
        if (seq === requestSeq.current) setLoading(false);
      });
  }, [chatId, offsetId, limit, refreshTick]);

  const scrollToListTop = () => {
    window.setTimeout(() => {
      listTopRef.current?.scrollIntoView({ behavior: "smooth", block: "start" });
    }, 60);
  };

  const goNext = () => {
    if (!data?.has_more || data.next_offset_id === null) return;
    const nextOffset = data.next_offset_id;
    setCursors((prev) => [...prev.slice(0, cursorIndex + 1), nextOffset]);
    setCursorIndex((index) => index + 1);
    scrollToListTop();
  };

  const goPrev = () => {
    if (cursorIndex <= 0) return;
    setCursorIndex((index) => index - 1);
    scrollToListTop();
  };

  const resetToFirstPage = () => {
    setCursors([0]);
    setCursorIndex(0);
    setRefreshTick((value) => value + 1);
    scrollToListTop();
  };

  const chatInfo: ChatInfo | null =
    data?.chat ??
    (initialChat
      ? {
          id: initialChat.id,
          title: initialChat.title,
          chat_type: initialChat.chat_type,
          chat_type_label: initialChat.chat_type_label,
          username: initialChat.username,
          has_photo: initialChat.has_photo,
          photo_id: initialChat.photo_id,
        }
      : null);

  const items = data?.items ?? [];
  const groups = groupMessages(items);
  const albumCount = groups.filter((group) => group.messages.length > 1).length;
  const chatTitle = chatInfo?.title || `聊天 ${chatId}`;

  const handleSelect = (message: MessageItem, options?: SelectOptions) => {
    setSelected({
      message,
      albumByDefault: Boolean(options?.albumByDefault),
      albumSize: options?.albumSize,
    });
  };

  return (
    <div className="page">
      <div className="chat-header">
        <button
          type="button"
          className="icon-btn chat-back"
          onClick={() => navigate("/chats")}
          aria-label="返回聊天列表"
        >
          <ArrowLeft size={19} />
        </button>
        <ChatAvatar
          chatId={chatInfo?.id ?? chatId}
          title={chatTitle}
          hasPhoto={chatInfo?.has_photo}
          photoId={chatInfo?.photo_id}
          size="md"
          loading="eager"
        />
        <div className="chat-header-info">
          <div className="chat-header-title-row">
            <h1 title={chatTitle}>{chatTitle}</h1>
            {chatInfo && (
              <span className={`type-badge type-${chatInfo.chat_type}`}>
                <ChatTypeIcon type={chatInfo.chat_type} size={12} />
                {chatInfo.chat_type_label}
              </span>
            )}
            {initialChat?.archived && (
              <span className="mini-badge">
                <Archive size={11} />
                归档
              </span>
            )}
          </div>
          <div className="chat-header-sub">
            {chatInfo?.username ? `@${chatInfo.username} · ` : ""}
            ID {chatInfo?.id ?? chatId}
            {initialChat?.date ? ` · 最近活跃 ${formatRelative(initialChat.date)}` : ""}
          </div>
        </div>
        <div className="chat-header-actions">
          <label className="header-select">
            <span>每页</span>
            <select
              className="select select-sm"
              value={limit}
              onChange={(event) => {
                setLimit(Number(event.target.value));
                setCursors([0]);
                setCursorIndex(0);
              }}
            >
              <option value={20}>20 条</option>
              <option value={30}>30 条</option>
              <option value={50}>50 条</option>
            </select>
          </label>
          <button
            type="button"
            className="btn btn-secondary btn-sm"
            onClick={resetToFirstPage}
            disabled={loading}
          >
            <RefreshCw size={14} className={loading ? "spin" : ""} />
            刷新
          </button>
        </div>
      </div>

      <div className="list-summary" ref={listTopRef}>
        <div>
          {data && !error ? (
            <>
              第 <strong>{cursorIndex + 1}</strong> 页 · 当前显示{" "}
              <strong>{items.length}</strong> 条消息
              {albumCount > 0 ? ` · 含 ${albumCount} 个相册` : ""}
              {data.has_more ? " · 还有更早的消息" : " · 已到达最早消息"}
            </>
          ) : (
            "按时间倒序，最新消息在前"
          )}
        </div>
        <div className="summary-page">
          相册消息已合并显示，点击缩略图或「下载」可选择画质、相册与评论
        </div>
      </div>

      {error && (
        <div className="error-panel">
          <AlertCircle size={20} />
          <div>
            <div className="error-panel-title">无法读取消息</div>
            <div className="error-panel-text">{error}</div>
          </div>
          <button
            type="button"
            className="btn btn-secondary btn-sm"
            onClick={() => setRefreshTick((value) => value + 1)}
          >
            重试
          </button>
        </div>
      )}

      {loading && !data ? (
        <div className="message-list">
          {Array.from({ length: 6 }).map((_, index) => (
            <div className="message-card message-skeleton" key={index}>
              <div className="skeleton skeleton-line w-20" />
              <div className="skeleton-lines">
                <div className="skeleton skeleton-line w-45" />
                <div className="skeleton skeleton-line w-90" />
                <div className="skeleton skeleton-line w-65" />
              </div>
            </div>
          ))}
        </div>
      ) : items.length === 0 && !error ? (
        <div className="empty-state">
          <div className="empty-icon">
            <MessageSquareText size={26} />
          </div>
          <h3>这个聊天还没有消息</h3>
          <p>如果是频道或群组，请确认当前账号有权限查看历史消息。</p>
          {cursorIndex > 0 && (
            <button type="button" className="btn btn-secondary btn-sm" onClick={goPrev}>
              返回上一页
            </button>
          )}
        </div>
      ) : (
        <div className={`message-list ${loading ? "is-loading" : ""}`}>
          {groups.map((group) =>
            group.messages.length > 1 ? (
              <AlbumCard
                key={group.key}
                group={group}
                chatId={chatInfo?.id ?? chatId}
                onSelect={handleSelect}
              />
            ) : (
              <MessageCard
                key={group.key}
                message={group.messages[0]}
                chatId={chatInfo?.id ?? chatId}
                onSelect={handleSelect}
              />
            ),
          )}
        </div>
      )}

      {!error && (items.length > 0 || cursorIndex > 0) && (
        <div className="pager-row">
          <button
            type="button"
            className="btn btn-secondary"
            onClick={goPrev}
            disabled={cursorIndex <= 0 || loading}
          >
            <ChevronLeft size={16} />
            上一页（更新）
          </button>
          <span className="pager-label">第 {cursorIndex + 1} 页</span>
          <button
            type="button"
            className="btn btn-secondary"
            onClick={goNext}
            disabled={!data?.has_more || loading}
          >
            下一页（更早）
            <ChevronRight size={16} />
          </button>
        </div>
      )}

      <DownloadOptionsDialog
        open={Boolean(selected)}
        onClose={() => setSelected(null)}
        chatId={chatInfo?.id ?? chatId}
        chatTitle={chatTitle}
        message={selected?.message ?? null}
        defaultAlbum={selected?.albumByDefault}
        albumSize={selected?.albumSize}
      />
    </div>
  );
}

export function ChatMessagesPage() {
  const { chatId = "" } = useParams();
  const location = useLocation();
  const initialChat = (location.state as LocationState | null)?.chat ?? null;
  return <ChatMessagesView key={chatId} chatId={chatId} initialChat={initialChat} />;
}
