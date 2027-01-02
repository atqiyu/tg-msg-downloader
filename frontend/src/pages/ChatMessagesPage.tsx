import {
  useCallback,
  useEffect,
  useLayoutEffect,
  useRef,
  useState,
  type FormEvent,
} from "react";
import {
  useLocation,
  useNavigate,
  useParams,
  useSearchParams,
} from "react-router-dom";
import {
  AlertCircle,
  Archive,
  ArrowDownToLine,
  ArrowLeft,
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
  Info,
  Link2,
  Loader2,
  MapPin,
  MessageCircle,
  MessageSquareText,
  Mic,
  Music,
  PlayCircle,
  RefreshCw,
  Reply,
  Search,
  Smile,
  X,
} from "lucide-react";
import { api } from "../api";
import type {
  ChatInfo,
  MessageItem,
  MessagesResponse,
} from "../types";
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

type InitialChatInfo = ChatInfo & {
  archived?: boolean;
  date?: string | null;
};

interface LocationState {
  chat?: InitialChatInfo;
}

interface AnchorQuery {
  messageId?: number;
  date?: string;
}

interface SelectOptions {
  albumByDefault?: boolean;
  albumSize?: number;
}

type SelectMessage = (message: MessageItem, options?: SelectOptions) => void;

function mergeMessages(...lists: MessageItem[][]): MessageItem[] {
  const byId = new Map<number, MessageItem>();
  for (const list of lists) {
    for (const item of list) {
      byId.set(item.id, item);
    }
  }
  return Array.from(byId.values()).sort((left, right) => right.id - left.id);
}

function looksLikeMessageLink(raw: string): boolean {
  const text = raw.trim().toLowerCase();
  if (!text) return false;
  if (
    text.startsWith("http://") ||
    text.startsWith("https://") ||
    text.startsWith("tg://")
  ) {
    return true;
  }
  return (
    text.startsWith("t.me/") ||
    text.startsWith("telegram.me/") ||
    text.includes("t.me/") ||
    text.includes("telegram.me/")
  );
}

function parseDateInput(raw: string): Date | null {
  const text = raw.trim();
  const match = text.match(
    /^(\d{4})[-/.](\d{1,2})[-/.](\d{1,2})(?:[ T](\d{1,2}):(\d{2})(?::(\d{2})(?:\.(\d{1,6}))?)?)?\s*(Z|[+-]\d{2}:?\d{2})?$/i,
  );
  if (!match) return null;
  const year = Number(match[1]);
  const month = Number(match[2]);
  const day = Number(match[3]);
  const hour = match[4] ? Number(match[4]) : 0;
  const minute = match[5] ? Number(match[5]) : 0;
  const second = match[6] ? Number(match[6]) : 0;
  const fraction = match[7] || "";
  const millisecond = fraction ? Number((fraction + "000").slice(0, 3)) : 0;
  const timezone = match[8] || "";
  if (
    month < 1 ||
    month > 12 ||
    day < 1 ||
    day > 31 ||
    hour > 23 ||
    minute > 59 ||
    second > 59
  ) {
    return null;
  }
  const normalizedLocal = new Date(
    year,
    month - 1,
    day,
    hour,
    minute,
    second,
    millisecond,
  );
  if (
    normalizedLocal.getFullYear() !== year ||
    normalizedLocal.getMonth() !== month - 1 ||
    normalizedLocal.getDate() !== day
  ) {
    return null;
  }
  if (!timezone) return normalizedLocal;
  if (timezone.toUpperCase() !== "Z") {
    const digits = timezone.slice(1).replace(":", "");
    const offsetHours = Number(digits.slice(0, 2));
    const offsetMinutes = Number(digits.slice(2, 4) || "0");
    if (offsetHours > 23 || offsetMinutes > 59) return null;
  }
  const pad = (value: number, length = 2) => String(value).padStart(length, "0");
  const zone =
    timezone.toUpperCase() === "Z"
      ? "Z"
      : timezone.replace(/^([+-]\d{2})(\d{2})$/, "$1:$2");
  const iso = `${pad(year, 4)}-${pad(month)}-${pad(day)}T${pad(hour)}:${pad(minute)}:${pad(second)}${fraction ? `.${fraction}` : ""}${zone}`;
  const parsed = new Date(iso);
  return Number.isNaN(parsed.getTime()) ? null : parsed;
}

function updateUrlForAnchor(chatId: string, query: AnchorQuery | null): void {
  if (typeof window === "undefined") return;
  const base = `/chats/${encodeURIComponent(chatId)}`;
  const historyState = window.history.state ?? null;
  if (!query) {
    window.history.replaceState(historyState, "", base);
    return;
  }
  const params = new URLSearchParams();
  if (query.messageId != null) {
    params.set("message_id", String(query.messageId));
  }
  if (query.date) {
    params.set("date", query.date);
  }
  const search = params.toString();
  window.history.replaceState(
    historyState,
    "",
    search ? `${base}?${search}` : base,
  );
}

function MessageCard({
  message,
  chatId,
  focused,
  onSelect,
}: {
  message: MessageItem;
  chatId: string | number;
  focused?: boolean;
  onSelect: SelectMessage;
}) {
  return (
    <article
      className={`message-card ${focused ? "is-focused" : ""}`}
      data-message-ids={String(message.id)}
      data-message-id={message.id}
    >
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
  focused,
  onSelect,
}: {
  group: MessageGroup;
  chatId: string | number;
  focused?: boolean;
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
    <article
      className={`message-card message-album-card ${focused ? "is-focused" : ""}`}
      data-message-ids={messages.map((message) => message.id).join(" ")}
    >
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
                dataMessageId={message.id}
                onClick={() =>
                  onSelect(message, {
                    albumByDefault: true,
                    albumSize: messages.length,
                  })
                }
              />
            ) : (
              <button
                key={message.id}
                type="button"
                className="message-thumb message-thumb-btn is-fallback"
                data-message-id={message.id}
                title="打开下载选项"
                aria-label={`下载消息 ${message.id} 的${message.media_label}`}
                onClick={() =>
                  onSelect(message, {
                    albumByDefault: true,
                    albumSize: messages.length,
                  })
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
  initialMessageId,
  initialDate,
}: {
  chatId: string;
  initialChat: InitialChatInfo | null;
  initialMessageId: number | null;
  initialDate: string | null;
}) {
  const navigate = useNavigate();
  const [limit, setLimit] = useState(20);
  const [items, setItems] = useState<MessageItem[]>([]);
  const [chatInfo, setChatInfo] = useState<ChatInfo | null>(initialChat);
  const [loadingInitial, setLoadingInitial] = useState(true);
  const [loadingOlder, setLoadingOlder] = useState(false);
  const [loadingNewer, setLoadingNewer] = useState(false);
  const [hasOlder, setHasOlder] = useState(false);
  const [hasNewer, setHasNewer] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [focusedId, setFocusedId] = useState<number | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [jumpInput, setJumpInput] = useState("");
  const [jumpError, setJumpError] = useState<string | null>(null);
  const [jumping, setJumping] = useState(false);
  const [selected, setSelected] = useState<{
    message: MessageItem;
    albumByDefault: boolean;
    albumSize?: number;
  } | null>(null);
  const [jumpOpen, setJumpOpen] = useState(false);

  const requestSeq = useRef(0);
  const generationRef = useRef(0);
  const limitRef = useRef(20);
  const itemsRef = useRef<MessageItem[]>([]);
  const loadingInitialRef = useRef(true);
  const loadingOlderRef = useRef(false);
  const loadingNewerRef = useRef(false);
  const hasOlderRef = useRef(false);
  const hasNewerRef = useRef(false);
  const anchorRef = useRef<AnchorQuery | null>(null);
  const pendingScrollModeRef = useRef<"bottom" | "focus" | null>(null);
  const pendingFocusIdRef = useRef<number | null>(null);
  const preserveScrollRef = useRef<{
    element: HTMLElement | null;
    topBefore: number;
    prevHeight: number;
    prevY: number;
  } | null>(null);
  const suppressAutoLoadUntilRef = useRef(0);
  const suppressTimerRef = useRef<number | null>(null);
  const autoLoadCheckRef = useRef<() => void>(() => {});
  const topSentinelRef = useRef<HTMLDivElement | null>(null);
  const bottomSentinelRef = useRef<HTMLDivElement | null>(null);

  const applyItems = useCallback((next: MessageItem[]) => {
    itemsRef.current = next;
    setItems(next);
  }, []);

  const loadLatest = useCallback(async () => {
    const seq = ++requestSeq.current;
    generationRef.current += 1;
    const batch = limitRef.current;
    loadingInitialRef.current = true;
    loadingOlderRef.current = false;
    loadingNewerRef.current = false;
    setLoadingInitial(true);
    setLoadingOlder(false);
    setLoadingNewer(false);
    setError(null);
    setNotice(null);
    setJumpError(null);
    setFocusedId(null);
    hasOlderRef.current = false;
    setHasOlder(false);
    hasNewerRef.current = false;
    setHasNewer(false);
    anchorRef.current = null;
    applyItems([]);
    updateUrlForAnchor(chatId, null);
    try {
      const response: MessagesResponse = await api.messages(chatId, 0, batch);
      if (seq !== requestSeq.current) return;
      setChatInfo(response.chat);
      if (response.items.length > 0) {
        pendingScrollModeRef.current = "bottom";
      }
      applyItems(response.items);
      const older = Boolean(response.has_more);
      hasOlderRef.current = older;
      setHasOlder(older);
    } catch (err) {
      if (seq !== requestSeq.current) return;
      setError(err instanceof Error ? err.message : "读取消息失败");
    } finally {
      if (seq === requestSeq.current) {
        loadingInitialRef.current = false;
        setLoadingInitial(false);
      }
    }
  }, [applyItems, chatId]);

  const loadAround = useCallback(
    async (query: AnchorQuery): Promise<boolean> => {
      const seq = ++requestSeq.current;
      generationRef.current += 1;
      const batch = limitRef.current;
      loadingInitialRef.current = true;
      loadingOlderRef.current = false;
      loadingNewerRef.current = false;
      setLoadingInitial(true);
      setLoadingOlder(false);
      setLoadingNewer(false);
      setError(null);
      setNotice(null);
      setJumpError(null);
      setFocusedId(null);
      hasOlderRef.current = false;
      setHasOlder(false);
      hasNewerRef.current = false;
      setHasNewer(false);
      anchorRef.current = query;
      applyItems([]);
      updateUrlForAnchor(chatId, query);
      try {
        const response = await api.messagesAround(chatId, {
          messageId: query.messageId ?? null,
          date: query.date ?? null,
          limit: batch,
        });
        if (seq !== requestSeq.current) return false;
        setChatInfo(response.chat);
        const anchor = response.anchor_id;
        hasNewerRef.current = response.has_newer;
        setHasNewer(response.has_newer);
        hasOlderRef.current = response.has_older;
        setHasOlder(response.has_older);
        setFocusedId(anchor);
        pendingFocusIdRef.current = anchor;
        pendingScrollModeRef.current = anchor != null ? "focus" : null;
        suppressAutoLoadUntilRef.current = performance.now() + 700;
        applyItems(response.items);

        let message: string | null = null;
        if (query.date) {
          message = anchor
            ? `已按日期「${query.date}」定位到消息 #${anchor} 附近`
            : `日期「${query.date}」附近没有可显示的消息`;
        } else if (query.messageId != null) {
          if (anchor == null) {
            message = `未找到消息 #${query.messageId}`;
          } else if (!response.anchor_found) {
            message = `未找到消息 #${query.messageId}，已定位到附近消息 #${anchor}`;
          } else {
            message = `已定位到消息 #${query.messageId}`;
          }
        }
        setNotice(message);
        return true;
      } catch (err) {
        if (seq !== requestSeq.current) return false;
        setError(err instanceof Error ? err.message : "跳转失败");
        return false;
      } finally {
        if (seq === requestSeq.current) {
          loadingInitialRef.current = false;
          setLoadingInitial(false);
        }
      }
    },
    [applyItems, chatId],
  );

  const loadOlder = useCallback(async () => {
    if (loadingInitialRef.current || loadingOlderRef.current || !hasOlderRef.current) {
      return;
    }
    const current = itemsRef.current;
    if (current.length === 0) return;
    const oldestId = current[current.length - 1].id;
    const generation = generationRef.current;
    loadingOlderRef.current = true;
    setLoadingOlder(true);
    try {
      const response = await api.messages(chatId, oldestId, limitRef.current);
      if (generation !== generationRef.current) return;
      if (response.items.length > 0) {
        // 在响应返回、写回 DOM 前重新采集滚动锚点，避免覆盖用户请求期间的滚动
        const anchorElement =
          Array.from(
            document.querySelectorAll<HTMLElement>("[data-message-ids]"),
          ).find((element) => element.getBoundingClientRect().bottom > 0) ??
          null;
        preserveScrollRef.current = {
          element: anchorElement,
          topBefore: anchorElement
            ? anchorElement.getBoundingClientRect().top + window.scrollY
            : 0,
          prevHeight: document.documentElement.scrollHeight,
          prevY: window.scrollY,
        };
        applyItems(mergeMessages(itemsRef.current, response.items));
      }
      setError(null);
      hasOlderRef.current = response.has_more;
      setHasOlder(response.has_more);
      setChatInfo((previous) => previous ?? response.chat);
    } catch (err) {
      if (generation === generationRef.current) {
        setError(err instanceof Error ? err.message : "加载更早消息失败");
      }
    } finally {
      if (generation === generationRef.current) {
        loadingOlderRef.current = false;
        setLoadingOlder(false);
      }
    }
  }, [applyItems, chatId]);

  const loadNewer = useCallback(async () => {
    if (loadingInitialRef.current || loadingNewerRef.current || !hasNewerRef.current) {
      return;
    }
    const current = itemsRef.current;
    if (current.length === 0) return;
    const newestId = current[0].id;
    const generation = generationRef.current;
    loadingNewerRef.current = true;
    setLoadingNewer(true);
    try {
      const response = await api.messagesNewer(
        chatId,
        newestId,
        limitRef.current,
      );
      if (generation !== generationRef.current) return;
      if (response.items.length > 0) {
        applyItems(mergeMessages(response.items, itemsRef.current));
      }
      setError(null);
      hasNewerRef.current = response.has_newer;
      setHasNewer(response.has_newer);
      setChatInfo((previous) => previous ?? response.chat);
    } catch (err) {
      if (generation === generationRef.current) {
        setError(err instanceof Error ? err.message : "加载更新消息失败");
      }
    } finally {
      if (generation === generationRef.current) {
        loadingNewerRef.current = false;
        setLoadingNewer(false);
      }
    }
  }, [applyItems, chatId]);

  const autoLoadCheck = useCallback(() => {
    if (loadingInitialRef.current) return;
    const now = performance.now();
    if (now < suppressAutoLoadUntilRef.current) {
      if (suppressTimerRef.current === null) {
        suppressTimerRef.current = window.setTimeout(() => {
          suppressTimerRef.current = null;
          autoLoadCheckRef.current();
        }, Math.max(50, suppressAutoLoadUntilRef.current - now + 30));
      }
      return;
    }
    const top = topSentinelRef.current;
    if (top && hasOlderRef.current && !loadingOlderRef.current) {
      const rect = top.getBoundingClientRect();
      // 仅当用户滚动到页面顶部附近时才补加载更早消息（固定顶栏始终可返回）
      if (rect.bottom > 0 && rect.top >= -180 && window.scrollY <= 200) {
        void loadOlder();
        return;
      }
    }
    const bottom = bottomSentinelRef.current;
    if (bottom && hasNewerRef.current && !loadingNewerRef.current) {
      const rect = bottom.getBoundingClientRect();
      if (
        rect.top <= window.innerHeight + 480 &&
        rect.bottom >= -200
      ) {
        void loadNewer();
      }
    }
  }, [loadNewer, loadOlder]);

  useEffect(() => {
    autoLoadCheckRef.current = autoLoadCheck;
  }, [autoLoadCheck]);

  useEffect(() => {
    if (initialMessageId != null) {
      void loadAround({ messageId: initialMessageId });
    } else if (initialDate) {
      void loadAround({ date: initialDate });
    } else {
      void loadLatest();
    }
    return () => {
      requestSeq.current += 1;
      generationRef.current += 1;
    };
    // 聊天切换时由父组件 key 重新挂载，这里只需按 chatId 初始化一次
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [chatId]);

  useEffect(() => {
    if (loadingInitial) return;
    const timer = window.setTimeout(() => autoLoadCheck(), 180);
    return () => window.clearTimeout(timer);
  }, [items, hasOlder, hasNewer, loadingInitial, autoLoadCheck]);

  useEffect(() => {
    const onScroll = () => autoLoadCheck();
    window.addEventListener("scroll", onScroll, { passive: true });
    window.addEventListener("resize", onScroll);
    return () => {
      window.removeEventListener("scroll", onScroll);
      window.removeEventListener("resize", onScroll);
      if (suppressTimerRef.current !== null) {
        window.clearTimeout(suppressTimerRef.current);
        suppressTimerRef.current = null;
      }
    };
  }, [autoLoadCheck]);

  useLayoutEffect(() => {
    const pendingScroll = preserveScrollRef.current;
    if (pendingScroll) {
      preserveScrollRef.current = null;
      let delta: number;
      if (pendingScroll.element && pendingScroll.element.isConnected) {
        const topAfter =
          pendingScroll.element.getBoundingClientRect().top + window.scrollY;
        delta = topAfter - pendingScroll.topBefore;
      } else {
        delta =
          document.documentElement.scrollHeight - pendingScroll.prevHeight;
      }
      if (delta !== 0) {
        window.scrollTo({
          top: Math.max(0, pendingScroll.prevY + delta),
          behavior: "auto",
        });
      }
      return;
    }
    const mode = pendingScrollModeRef.current;
    if (!mode) return;
    pendingScrollModeRef.current = null;
    if (mode === "bottom") {
      window.scrollTo({
        top: document.documentElement.scrollHeight,
        behavior: "auto",
      });
    } else if (mode === "focus") {
      const target = pendingFocusIdRef.current;
      pendingFocusIdRef.current = null;
      if (target != null) {
        const group = document.querySelector<HTMLElement>(
          `[data-message-ids~="${target}"]`,
        );
        const anchorChild = document.querySelector<HTMLElement>(
          `[data-message-id="${target}"]`,
        );
        const element = anchorChild ?? group;
        if (element) {
          const sidebar = document.querySelector<HTMLElement>(".sidebar");
          const sidebarRect = sidebar?.getBoundingClientRect();
          const stickyTopHeight =
            sidebarRect &&
            sidebarRect.width >= window.innerWidth - 2 &&
            sidebarRect.top <= 0
              ? sidebarRect.height
              : 0;
          const rect = element.getBoundingClientRect();
          if (rect.height > window.innerHeight - 100 - stickyTopHeight) {
            // 卡片比视口还高时对齐顶部，并避开移动端的 sticky 导航栏
            window.scrollTo({
              top: Math.max(
                0,
                window.scrollY + rect.top - stickyTopHeight - 16,
              ),
              behavior: "auto",
            });
          } else {
            element.scrollIntoView({ behavior: "auto", block: "center" });
            const afterRect = element.getBoundingClientRect();
            if (stickyTopHeight > 0 && afterRect.top < stickyTopHeight + 8) {
              window.scrollTo({
                top: Math.max(
                  0,
                  window.scrollY + afterRect.top - stickyTopHeight - 16,
                ),
                behavior: "auto",
              });
            }
          }
        }
      }
    }
  }, [items]);

  const reloadCurrent = useCallback(() => {
    if (loadingInitialRef.current) return;
    const anchor = anchorRef.current;
    if (anchor && (anchor.messageId != null || anchor.date)) {
      void loadAround(anchor);
    } else {
      void loadLatest();
    }
  }, [loadAround, loadLatest]);

  const handleLimitChange = (value: number) => {
    limitRef.current = value;
    setLimit(value);
    const anchor = anchorRef.current;
    if (anchor && (anchor.messageId != null || anchor.date)) {
      void loadAround(anchor);
    } else {
      void loadLatest();
    }
  };

  const handleJump = async (event: FormEvent) => {
    event.preventDefault();
    if (jumping) return;
    const raw = jumpInput.trim();
    setJumpError(null);
    if (!raw) {
      setJumpError("请输入消息 ID、日期或消息链接");
      return;
    }

    if (looksLikeMessageLink(raw)) {
      setJumping(true);
      try {
        const resolved = await api.resolveLink(raw);
        const targetChatId = String(resolved.chat.id);
        if (targetChatId === String(chatId)) {
          const ok = await loadAround({ messageId: resolved.message_id });
          if (ok) setJumpInput("");
        } else {
          navigate(
            `/chats/${encodeURIComponent(targetChatId)}?message_id=${resolved.message_id}`,
            { state: { chat: resolved.chat } },
          );
          setJumpInput("");
        }
      } catch (err) {
        setJumpError(err instanceof Error ? err.message : "无法打开该消息链接");
      } finally {
        setJumping(false);
      }
      return;
    }

    if (/^\d+$/.test(raw)) {
      const messageId = Number(raw);
      if (!Number.isSafeInteger(messageId) || messageId <= 0) {
        setJumpError("消息 ID 必须是正整数");
        return;
      }
      setJumping(true);
      try {
        const ok = await loadAround({ messageId });
        if (ok) setJumpInput("");
      } finally {
        setJumping(false);
      }
      return;
    }

    if (!parseDateInput(raw)) {
      setJumpError(
        "请输入消息 ID、日期（如 2026-01-01 或 2026-01-01 12:30）或消息链接",
      );
      return;
    }
    setJumping(true);
    try {
      const ok = await loadAround({ date: raw });
      if (ok) setJumpInput("");
    } finally {
      setJumping(false);
    }
  };

  const chatTitle = chatInfo?.title || initialChat?.title || `聊天 ${chatId}`;
  const groupsDesc = groupMessages(items);
  const groups = [...groupsDesc].reverse();
  const albumCount = groupsDesc.filter((group) => group.messages.length > 1).length;
  const oldestId = items.length > 0 ? items[items.length - 1].id : null;
  const newestId = items.length > 0 ? items[0].id : null;

  const handleSelect = (message: MessageItem, options?: SelectOptions) => {
    setSelected({
      message,
      albumByDefault: options?.albumByDefault ?? true,
      albumSize: options?.albumSize,
    });
  };

  const handleBack = () => {
    const state = window.history.state as { idx?: number } | null;
    if (state && typeof state.idx === "number" && state.idx > 0) {
      navigate(-1);
    } else {
      navigate("/chats", { replace: true });
    }
  };

  return (
    <div className="page chat-page">
      <div className="chat-header">
        <button
          type="button"
          className="icon-btn chat-back"
          onClick={handleBack}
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
            {initialChat?.date
              ? ` · 最近活跃 ${formatRelative(initialChat.date)}`
              : ""}
          </div>
        </div>
        <div className="chat-header-actions">
          <label className="header-select">
            <span>每批</span>
            <select
              className="select select-sm"
              value={limit}
              onChange={(event) => handleLimitChange(Number(event.target.value))}
              disabled={loadingInitial}
            >
              <option value={20}>20 条</option>
              <option value={30}>30 条</option>
              <option value={50}>50 条</option>
            </select>
          </label>
          <button
            type="button"
            className="icon-btn chat-search-toggle"
            onClick={() => setJumpOpen((value) => !value)}
            aria-label={jumpOpen ? "关闭搜索与跳转" : "搜索与跳转"}
            title={jumpOpen ? "关闭搜索与跳转" : "搜索与跳转"}
            aria-expanded={jumpOpen}
          >
            {jumpOpen ? <X size={19} /> : <Search size={19} />}
          </button>
          <button
            type="button"
            className="btn btn-secondary btn-sm chat-refresh-btn"
            onClick={reloadCurrent}
            disabled={loadingInitial}
            title="刷新消息"
          >
            <RefreshCw size={14} className={loadingInitial ? "spin" : ""} />
            <span className="chat-refresh-label">刷新</span>
          </button>
        </div>
      </div>

      <form
        className={`jump-bar ${jumpOpen ? "mobile-open" : ""}`}
        onSubmit={(event) => void handleJump(event)}
      >
        <div className="jump-bar-row">
          <div className="jump-input-wrap">
            <Search size={16} />
            <input
              className="input input-sm"
              value={jumpInput}
              onChange={(event) => setJumpInput(event.target.value)}
              placeholder="输入消息 ID、日期（如 2026-01-01 或 2026-01-01 12:30）或消息链接…"
              spellCheck={false}
              autoComplete="off"
              aria-label="跳转到消息或日期"
              disabled={jumping}
            />
          </div>
          <button
            type="submit"
            className="btn btn-primary btn-sm"
            disabled={jumping || loadingInitial || !jumpInput.trim()}
          >
            {jumping ? (
              <Loader2 size={14} className="spin" />
            ) : (
              <Search size={14} />
            )}
            跳转
          </button>
          <button
            type="button"
            className="btn btn-secondary btn-sm"
            onClick={() => {
              if (!loadingInitialRef.current) void loadLatest();
            }}
            disabled={loadingInitial || jumping}
          >
            <ArrowDownToLine size={14} />
            回到最新
          </button>
        </div>
        {jumpError && (
          <div className="jump-feedback jump-feedback-error" role="alert">
            <AlertCircle size={14} />
            {jumpError}
          </div>
        )}
        {notice && (
          <div className="jump-feedback jump-feedback-info">
            <Info size={14} />
            {notice}
          </div>
        )}
      </form>

      <div className="list-summary">
        <div>
          {loadingInitial ? (
            "正在加载消息…"
          ) : items.length > 0 ? (
            <>
              已加载 <strong>{items.length}</strong> 条消息 · 时间正序（早 → 晚）
              {albumCount > 0 ? ` · 含 ${albumCount} 个相册` : ""}
            </>
          ) : error ? (
            "消息读取失败"
          ) : (
            "这个聊天还没有消息"
          )}
        </div>
        {items.length > 0 && (
          <div className="summary-page">
            #{oldestId} – #{newestId} · {hasOlder ? "上方还有更早消息" : "已到最早消息"}
            {" · "}
            {hasNewer ? "下方还有更新消息" : "已到最新消息"}
          </div>
        )}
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
            onClick={reloadCurrent}
            disabled={loadingInitial}
          >
            重试
          </button>
        </div>
      )}

      {loadingInitial && items.length === 0 ? (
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
        </div>
      ) : items.length > 0 ? (
        <div className={`message-stream ${loadingInitial ? "is-loading" : ""}`}>
          <div className="stream-edge" ref={topSentinelRef}>
            {loadingOlder ? (
              <span className="stream-edge-status">
                <Loader2 size={14} className="spin" />
                正在加载更早的消息…
              </span>
            ) : hasOlder ? (
              <button
                type="button"
                className="btn btn-secondary btn-sm"
                onClick={() => void loadOlder()}
              >
                加载更早的消息
              </button>
            ) : (
              <span className="stream-edge-status muted">已到达最早消息</span>
            )}
          </div>

          <div className="message-list">
            {groups.map((group) =>
              group.messages.length > 1 ? (
                <AlbumCard
                  key={group.key}
                  group={group}
                  chatId={chatInfo?.id ?? chatId}
                  focused={
                    focusedId !== null &&
                    group.messages.some((message) => message.id === focusedId)
                  }
                  onSelect={handleSelect}
                />
              ) : (
                <MessageCard
                  key={group.key}
                  message={group.messages[0]}
                  chatId={chatInfo?.id ?? chatId}
                  focused={focusedId === group.messages[0].id}
                  onSelect={handleSelect}
                />
              ),
            )}
          </div>

          <div className="stream-edge" ref={bottomSentinelRef}>
            {loadingNewer ? (
              <span className="stream-edge-status">
                <Loader2 size={14} className="spin" />
                正在加载更新消息…
              </span>
            ) : hasNewer ? (
              <button
                type="button"
                className="btn btn-secondary btn-sm"
                onClick={() => void loadNewer()}
              >
                加载更新消息
              </button>
            ) : (
              <span className="stream-edge-status muted">已到达最新消息</span>
            )}
          </div>
        </div>
      ) : null}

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
  const [searchParams] = useSearchParams();
  const initialChat = (location.state as LocationState | null)?.chat ?? null;
  const rawMessageId = searchParams.get("message_id");
  const parsedMessageId =
    rawMessageId && /^\d+$/.test(rawMessageId) ? Number(rawMessageId) : null;
  const initialMessageId =
    parsedMessageId != null &&
    Number.isSafeInteger(parsedMessageId) &&
    parsedMessageId > 0
      ? parsedMessageId
      : null;
  const initialDate = searchParams.get("date");
  return (
    <ChatMessagesView
      key={chatId}
      chatId={chatId}
      initialChat={initialChat}
      initialMessageId={initialMessageId}
      initialDate={initialDate}
    />
  );
}
