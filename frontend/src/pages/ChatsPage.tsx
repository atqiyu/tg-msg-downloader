import { useCallback, useEffect, useRef, useState, type FormEvent } from "react";
import { useNavigate } from "react-router-dom";
import {
  AlertCircle,
  Archive,
  ArrowRight,
  ChevronLeft,
  ChevronRight,
  Hash,
  Link2,
  Loader2,
  Megaphone,
  MessageCircle,
  RefreshCw,
  Search,
  User,
  Users,
  X,
} from "lucide-react";
import { api } from "../api";
import type { ChatItem, ChatListResponse } from "../types";
import { chatTypeLabel, formatRelative } from "../format";
import { ChatAvatar } from "../components/ChatAvatar";

const TYPE_FILTERS: Array<{ value: string | null; label: string }> = [
  { value: null, label: "全部" },
  { value: "channel", label: "频道" },
  { value: "supergroup", label: "超级群" },
  { value: "group", label: "群组" },
  { value: "private", label: "私聊" },
];

export function ChatTypeIcon({ type, size = 14 }: { type: string; size?: number }) {
  if (type === "channel") return <Megaphone size={size} />;
  if (type === "supergroup") return <Users size={size} />;
  if (type === "group") return <MessageCircle size={size} />;
  return <User size={size} />;
}

function pageNumbers(current: number, total: number): Array<number | "…"> {
  if (total <= 7) return Array.from({ length: total }, (_, index) => index + 1);
  const pages = new Set<number>([1, total, current - 1, current, current + 1]);
  const sorted = Array.from(pages)
    .filter((page) => page >= 1 && page <= total)
    .sort((a, b) => a - b);
  const result: Array<number | "…"> = [];
  let previous = 0;
  for (const page of sorted) {
    if (previous && page - previous > 1) result.push("…");
    result.push(page);
    previous = page;
  }
  return result;
}

export function ChatsPage() {
  const navigate = useNavigate();
  const [keywordInput, setKeywordInput] = useState("");
  const [keyword, setKeyword] = useState("");
  const [typeFilter, setTypeFilter] = useState<string | null>(null);
  const [includeArchived, setIncludeArchived] = useState(true);
  const [page, setPage] = useState(1);
  const [data, setData] = useState<ChatListResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [refreshTick, setRefreshTick] = useState(0);
  const [linkInput, setLinkInput] = useState("");
  const [linkError, setLinkError] = useState<string | null>(null);
  const [openingLink, setOpeningLink] = useState(false);
  const forceRefreshRef = useRef(false);
  const requestSeq = useRef(0);

  useEffect(() => {
    const timer = window.setTimeout(() => {
      setKeyword(keywordInput.trim());
      setPage(1);
    }, 280);
    return () => window.clearTimeout(timer);
  }, [keywordInput]);

  useEffect(() => {
    const seq = ++requestSeq.current;
    setLoading(true);
    setError(null);
    const force = forceRefreshRef.current;
    forceRefreshRef.current = false;
    api
      .chats({
        keyword,
        type: typeFilter,
        page,
        pageSize: 24,
        includeArchived,
        refresh: force,
      })
      .then((response) => {
        if (seq !== requestSeq.current) return;
        setData(response);
        if (response.page !== page) setPage(response.page);
      })
      .catch((err) => {
        if (seq !== requestSeq.current) return;
        setError(err instanceof Error ? err.message : "读取聊天列表失败");
      })
      .finally(() => {
        if (seq === requestSeq.current) setLoading(false);
      });
  }, [keyword, typeFilter, includeArchived, page, refreshTick]);

  const handleRefresh = useCallback(() => {
    forceRefreshRef.current = true;
    setRefreshTick((value) => value + 1);
  }, []);

  const selectType = (value: string | null) => {
    setTypeFilter(value);
    setPage(1);
  };

  const handleOpenLink = async (event: FormEvent) => {
    event.preventDefault();
    if (openingLink) return;
    const raw = linkInput.trim();
    setLinkError(null);
    if (!raw) {
      setLinkError("请输入 Telegram 消息链接");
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
      setLinkError(err instanceof Error ? err.message : "无法打开该消息链接");
    } finally {
      setOpeningLink(false);
    }
  };

  const items: ChatItem[] = data?.items ?? [];
  const total = data?.total ?? 0;
  const pages = data?.pages ?? 0;
  const currentPage = data?.page ?? page;
  const hasFilter = Boolean(keyword || typeFilter);

  return (
    <div className="page">
      <header className="page-header">
        <div>
          <div className="page-kicker">CHATS</div>
          <h1>聊天与频道</h1>
          <p>
            浏览当前账号的全部频道、群组和私聊，按关键词或类型筛选；也可以直接粘贴消息链接，
            打开对应聊天并定位到目标消息。
          </p>
        </div>
        <div className="header-actions">
          <button
            type="button"
            className="btn btn-secondary"
            onClick={handleRefresh}
            disabled={loading}
          >
            <RefreshCw size={15} className={loading ? "spin" : ""} />
            刷新列表
          </button>
        </div>
      </header>

      <form className="link-open-panel" onSubmit={(event) => void handleOpenLink(event)}>
        <div className="link-open-head">
          <span className="link-open-icon">
            <Link2 size={17} />
          </span>
          <div>
            <div className="link-open-title">打开消息链接</div>
            <div className="link-open-desc">
              粘贴消息链接直接进入对应群组/频道/聊天，并定位到这条消息，可上下滚动加载前后消息。
            </div>
          </div>
        </div>
        <div className="link-open-row">
          <div className="input-with-icon link-open-input">
            <Link2 size={16} />
            <input
              className="input input-sm"
              value={linkInput}
              onChange={(event) => setLinkInput(event.target.value)}
              placeholder="https://t.me/channel_name/123 或 https://t.me/c/1234567890/123"
              spellCheck={false}
              autoComplete="off"
              aria-label="消息链接"
              disabled={openingLink}
            />
          </div>
          <button
            type="submit"
            className="btn btn-primary btn-sm"
            disabled={openingLink || !linkInput.trim()}
          >
            {openingLink ? (
              <Loader2 size={14} className="spin" />
            ) : (
              <ArrowRight size={14} />
            )}
            打开并定位
          </button>
        </div>
        {linkError && (
          <div className="jump-feedback jump-feedback-error" role="alert">
            <AlertCircle size={14} />
            {linkError}
          </div>
        )}
      </form>

      <section className="filter-panel">
        <div className="search-box">
          <Search size={18} />
          <input
            value={keywordInput}
            onChange={(event) => setKeywordInput(event.target.value)}
            placeholder="搜索名称、@用户名、聊天 ID…（空格分隔多个关键词）"
            spellCheck={false}
            autoComplete="off"
            aria-label="搜索聊天"
          />
          {keywordInput && (
            <button
              type="button"
              className="search-clear"
              onClick={() => setKeywordInput("")}
              aria-label="清空搜索"
            >
              <X size={15} />
            </button>
          )}
          {loading && keyword !== keywordInput.trim() && (
            <Loader2 size={15} className="spin search-loading" />
          )}
        </div>

        <div className="filter-row">
          <div className="filter-pills" role="group" aria-label="聊天类型">
            {TYPE_FILTERS.map((filter) => {
              const count =
                filter.value === null
                  ? data?.keyword_total ?? data?.all_total
                  : data?.type_counts?.[filter.value] ?? 0;
              return (
                <button
                  key={filter.label}
                  type="button"
                  className={`filter-pill ${typeFilter === filter.value ? "active" : ""}`}
                  onClick={() => selectType(filter.value)}
                >
                  {filter.label}
                  {count !== undefined && <span className="pill-count">{count}</span>}
                </button>
              );
            })}
          </div>

          <label className="archive-toggle">
            <input
              type="checkbox"
              checked={includeArchived}
              onChange={(event) => {
                setIncludeArchived(event.target.checked);
                setPage(1);
              }}
            />
            <span className="switch-ui" />
            <Archive size={14} />
            包含归档
            {data?.archived_count ? (
              <span className="pill-count">{data.archived_count}</span>
            ) : null}
          </label>
        </div>
      </section>

      <div className="list-summary">
        <div>
          {data ? (
            hasFilter ? (
              <>
                找到 <strong>{total}</strong> 个匹配的聊天
                {keyword && (
                  <span className="summary-tag">
                    <Hash size={12} />
                    {keyword}
                  </span>
                )}
                {typeFilter && (
                  <span className="summary-tag">{chatTypeLabel(typeFilter)}</span>
                )}
              </>
            ) : (
              <>
                当前账号共 <strong>{total}</strong> 个聊天
                {data.archived_count > 0 && includeArchived
                  ? `（含 ${data.archived_count} 个归档）`
                  : ""}
              </>
            )
          ) : (
            "正在载入…"
          )}
        </div>
        {pages > 0 && (
          <div className="summary-page">
            第 {currentPage} / {pages} 页
          </div>
        )}
      </div>

      {error && (
        <div className="error-panel">
          <AlertCircle size={20} />
          <div>
            <div className="error-panel-title">无法读取聊天列表</div>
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
        <div className="chat-grid">
          {Array.from({ length: 8 }).map((_, index) => (
            <div className="chat-card chat-card-skeleton" key={index}>
              <div className="skeleton skeleton-avatar" />
              <div className="skeleton-lines">
                <div className="skeleton skeleton-line w-70" />
                <div className="skeleton skeleton-line w-45" />
                <div className="skeleton skeleton-line w-55" />
              </div>
            </div>
          ))}
        </div>
      ) : items.length === 0 && !error ? (
        <div className="empty-state">
          <div className="empty-icon">
            <Search size={26} />
          </div>
          <h3>没有找到匹配的聊天</h3>
          <p>
            {hasFilter
              ? "试试更短的关键词、切换类型，或清空筛选条件。"
              : "当前账号没有可显示的聊天。"}
          </p>
          {hasFilter && (
            <button
              type="button"
              className="btn btn-secondary btn-sm"
              onClick={() => {
                setKeywordInput("");
                setKeyword("");
                setTypeFilter(null);
                setPage(1);
              }}
            >
              清空筛选
            </button>
          )}
        </div>
      ) : (
        <div className={`chat-grid ${loading ? "is-loading" : ""}`}>
          {items.map((chat) => (
            <button
              type="button"
              key={chat.id}
              className="chat-card"
              onClick={() => navigate(`/chats/${chat.id}`, { state: { chat } })}
            >
              <ChatAvatar
                chatId={chat.id}
                title={chat.title || "(无标题)"}
                hasPhoto={chat.has_photo}
                photoId={chat.photo_id}
                size="md"
              />
              <div className="chat-card-body">
                <div className="chat-card-title-row">
                  <span className="chat-card-title" title={chat.title}>
                    {chat.title || "(无标题)"}
                  </span>
                  <ArrowRight size={16} className="chat-card-arrow" />
                </div>
                <div className="chat-card-sub">
                  {chat.username ? (
                    <span>@{chat.username}</span>
                  ) : (
                    <span>
                      {chat.chat_type === "private"
                        ? `用户 ID ${chat.raw_id}`
                        : `聊天 ID ${chat.id}`}
                    </span>
                  )}
                  {chat.date && <span>· {formatRelative(chat.date)}</span>}
                </div>
                <div className="chat-card-tags">
                  <span className={`type-badge type-${chat.chat_type}`}>
                    <ChatTypeIcon type={chat.chat_type} size={12} />
                    {chat.chat_type_label || chatTypeLabel(chat.chat_type)}
                  </span>
                  {chat.archived && (
                    <span className="mini-badge">
                      <Archive size={11} />
                      归档
                    </span>
                  )}
                  {chat.unread > 0 && (
                    <span className="unread-badge">{chat.unread} 未读</span>
                  )}
                </div>
              </div>
            </button>
          ))}
        </div>
      )}

      {pages > 1 && (
        <div className="pagination">
          <button
            type="button"
            className="page-btn"
            onClick={() => setPage((value) => Math.max(1, value - 1))}
            disabled={currentPage <= 1 || loading}
            aria-label="上一页"
          >
            <ChevronLeft size={16} />
          </button>
          {pageNumbers(currentPage, pages).map((item, index) =>
            item === "…" ? (
              <span className="page-ellipsis" key={`gap-${index}`}>
                …
              </span>
            ) : (
              <button
                key={item}
                type="button"
                className={`page-btn ${item === currentPage ? "active" : ""}`}
                onClick={() => setPage(item)}
                disabled={loading}
              >
                {item}
              </button>
            ),
          )}
          <button
            type="button"
            className="page-btn"
            onClick={() => setPage((value) => Math.min(pages, value + 1))}
            disabled={currentPage >= pages || loading}
            aria-label="下一页"
          >
            <ChevronRight size={16} />
          </button>
        </div>
      )}
    </div>
  );
}
