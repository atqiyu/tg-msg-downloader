import { useMemo, useState } from "react";
import { useNavigate } from "react-router-dom";
import {
  CheckCircle2,
  Clock3,
  Download,
  History,
  ListFilter,
  Loader2,
  RefreshCw,
  XCircle,
} from "lucide-react";
import { useApp } from "../AppContext";
import { TaskCard } from "../components/TaskCard";

type FilterKey = "all" | "active" | "completed" | "failed" | "cancelled";

const FILTERS: Array<{ key: FilterKey; label: string }> = [
  { key: "all", label: "全部" },
  { key: "active", label: "进行中" },
  { key: "completed", label: "已完成" },
  { key: "failed", label: "失败" },
  { key: "cancelled", label: "已取消" },
];

export function HistoryPage() {
  const { tasks, refreshTasks } = useApp();
  const navigate = useNavigate();
  const [filter, setFilter] = useState<FilterKey>("all");
  const [refreshing, setRefreshing] = useState(false);

  const counts = useMemo(() => {
    const result: Record<FilterKey, number> = {
      all: tasks.length,
      active: 0,
      completed: 0,
      failed: 0,
      cancelled: 0,
    };
    for (const task of tasks) {
      if (task.status === "queued" || task.status === "running") result.active += 1;
      else if (task.status === "completed") result.completed += 1;
      else if (task.status === "failed") result.failed += 1;
      else if (task.status === "cancelled") result.cancelled += 1;
    }
    return result;
  }, [tasks]);

  const filtered = useMemo(() => {
    if (filter === "all") return tasks;
    if (filter === "active") {
      return tasks.filter((task) => task.status === "queued" || task.status === "running");
    }
    return tasks.filter((task) => task.status === filter);
  }, [filter, tasks]);

  const handleRefresh = async () => {
    setRefreshing(true);
    try {
      await refreshTasks();
    } finally {
      setRefreshing(false);
    }
  };

  return (
    <div className="page">
      <header className="page-header">
        <div>
          <div className="page-kicker">HISTORY</div>
          <h1>下载记录</h1>
          <p>查看进行中和历史下载任务，重新预览媒体、下载文件或检查失败原因。</p>
        </div>
        <div className="header-actions">
          <button
            type="button"
            className="btn btn-secondary"
            onClick={() => void handleRefresh()}
            disabled={refreshing}
          >
            {refreshing ? <Loader2 size={15} className="spin" /> : <RefreshCw size={15} />}
            刷新记录
          </button>
        </div>
      </header>

      <div className="stats-grid">
        <div className="stat-card">
          <div className="stat-icon stat-icon-blue">
            <History size={20} />
          </div>
          <div>
            <div className="stat-value">{counts.all}</div>
            <div className="stat-label">全部任务</div>
          </div>
        </div>
        <div className="stat-card">
          <div className="stat-icon stat-icon-cyan">
            <Clock3 size={20} />
          </div>
          <div>
            <div className="stat-value">{counts.active}</div>
            <div className="stat-label">正在下载</div>
          </div>
        </div>
        <div className="stat-card">
          <div className="stat-icon stat-icon-green">
            <CheckCircle2 size={20} />
          </div>
          <div>
            <div className="stat-value">{counts.completed}</div>
            <div className="stat-label">已完成</div>
          </div>
        </div>
        <div className="stat-card">
          <div className="stat-icon stat-icon-red">
            <XCircle size={20} />
          </div>
          <div>
            <div className="stat-value">{counts.failed + counts.cancelled}</div>
            <div className="stat-label">失败 / 取消</div>
          </div>
        </div>
      </div>

      <div className="history-toolbar">
        <div className="filter-pills">
          {FILTERS.map((item) => (
            <button
              key={item.key}
              type="button"
              className={`filter-pill ${filter === item.key ? "active" : ""}`}
              onClick={() => setFilter(item.key)}
            >
              {item.label}
              <span className="pill-count">{counts[item.key]}</span>
            </button>
          ))}
        </div>
        <span className="history-tip">
          <ListFilter size={14} />
          记录保留最近 80 条，最多同时下载 2 个任务
        </span>
      </div>

      {filtered.length === 0 ? (
        <div className="empty-state">
          <div className="empty-icon">
            {filter === "all" ? <Download size={26} /> : <ListFilter size={26} />}
          </div>
          <h3>{filter === "all" ? "还没有下载任务" : "该分类下没有任务"}</h3>
          <p>
            {filter === "all"
              ? "粘贴一条 Telegram 消息链接，或从聊天列表中选择消息开始下载。"
              : "切换其他状态筛选查看已有记录。"}
          </p>
          {filter === "all" && (
            <button type="button" className="btn btn-primary" onClick={() => navigate("/")}>
              <Download size={16} />
              去下载消息
            </button>
          )}
        </div>
      ) : (
        <div className="task-list">
          {filtered.map((task) => (
            <TaskCard key={task.id} task={task} />
          ))}
        </div>
      )}
    </div>
  );
}
