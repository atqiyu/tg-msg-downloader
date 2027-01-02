import { useEffect, useMemo, useRef, useState } from "react";
import { useNavigate } from "react-router-dom";
import {
  CheckCircle2,
  Clock3,
  Download,
  FileJson,
  History,
  ListFilter,
  Loader2,
  RefreshCw,
  Trash2,
  Upload,
  XCircle,
} from "lucide-react";
import { api } from "../api";
import { getAndroidBridge } from "../android";
import { useApp } from "../AppContext";
import { TaskCard } from "../components/TaskCard";
import { Modal } from "../components/Modal";

type FilterKey = "all" | "active" | "completed" | "failed" | "cancelled";

const FILTERS: Array<{ key: FilterKey; label: string }> = [
  { key: "all", label: "全部" },
  { key: "active", label: "进行中" },
  { key: "completed", label: "已完成" },
  { key: "failed", label: "失败" },
  { key: "cancelled", label: "已取消" },
];

interface PendingImport {
  name: string;
  payload: unknown;
  taskCount: number;
}

function parseImportPayload(text: string): PendingImport["payload"] {
  const parsed: unknown = JSON.parse(text);
  if (Array.isArray(parsed)) return parsed;
  if (parsed && typeof parsed === "object") {
    const record = parsed as Record<string, unknown>;
    if (
      record.format !== undefined &&
      record.format !== "tgmsg-download-history"
    ) {
      throw new Error("不是有效的 tgmsg 下载记录文件");
    }
    if (!Array.isArray(record.tasks)) {
      throw new Error("导入文件缺少 tasks 列表");
    }
    return parsed;
  }
  throw new Error("导入文件不是有效的下载记录");
}

function countTasks(payload: unknown): number {
  if (Array.isArray(payload)) return payload.length;
  if (payload && typeof payload === "object") {
    const tasks = (payload as { tasks?: unknown }).tasks;
    return Array.isArray(tasks) ? tasks.length : 0;
  }
  return 0;
}

export function HistoryPage() {
  const { tasks, refreshTasks, notify } = useApp();
  const navigate = useNavigate();
  const androidBridge = getAndroidBridge();
  const [filter, setFilter] = useState<FilterKey>("all");
  const [refreshing, setRefreshing] = useState(false);
  const [pendingImport, setPendingImport] = useState<PendingImport | null>(null);
  const [importMode, setImportMode] = useState<"merge" | "replace">("merge");
  const [importing, setImporting] = useState(false);
  const [importError, setImportError] = useState<string | null>(null);
  const fileInputRef = useRef<HTMLInputElement | null>(null);
  const [selectionMode, setSelectionMode] = useState(false);
  const [selectedIds, setSelectedIds] = useState<Set<string>>(new Set());
  const [deleteOpen, setDeleteOpen] = useState(false);
  const [deleteFiles, setDeleteFiles] = useState(false);
  const [deleting, setDeleting] = useState(false);
  const [deleteError, setDeleteError] = useState<string | null>(null);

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

  const selectableTasks = useMemo(
    () =>
      filtered.filter(
        (task) => task.status !== "queued" && task.status !== "running",
      ),
    [filtered],
  );
  const allSelectableSelected =
    selectableTasks.length > 0 &&
    selectableTasks.every((task) => selectedIds.has(task.id));
  const selectedTasks = useMemo(
    () => tasks.filter((task) => selectedIds.has(task.id)),
    [tasks, selectedIds],
  );
  const selectedExportedCount = useMemo(
    () =>
      selectedTasks.reduce(
        (total, task) =>
          total +
          (task.result?.artifacts ?? []).filter(
            (artifact) => artifact.exported && artifact.exported_to,
          ).length,
        0,
      ),
    [selectedTasks],
  );

  useEffect(() => {
    setSelectedIds((previous) => {
      if (previous.size === 0) return previous;
      const existing = new Set(tasks.map((task) => task.id));
      const next = new Set(Array.from(previous).filter((id) => existing.has(id)));
      return next.size === previous.size ? previous : next;
    });
  }, [tasks]);

  const handleRefresh = async () => {
    setRefreshing(true);
    try {
      await refreshTasks();
    } finally {
      setRefreshing(false);
    }
  };

  const handleFilePicked = async (file: File | null) => {
    if (!file) return;
    try {
      const text = await file.text();
      const payload = parseImportPayload(text);
      const taskCount = countTasks(payload);
      setImportError(null);
      setImportMode("merge");
      setPendingImport({ name: file.name || "history.json", payload, taskCount });
    } catch (err) {
      notify(
        err instanceof Error ? err.message : "无法读取导入文件",
        "error",
      );
    }
  };

  const handleImport = async () => {
    if (!pendingImport || importing) return;
    setImporting(true);
    setImportError(null);
    try {
      const result = await api.importHistory(pendingImport.payload, importMode);
      const parts = [`已导入 ${result.imported} 条记录`];
      if (result.duplicates > 0) parts.push(`跳过重复 ${result.duplicates} 条`);
      if (result.skipped > 0) parts.push(`忽略无效 ${result.skipped} 条`);
      notify(parts.join("，"), "success");
      setPendingImport(null);
      await refreshTasks();
    } catch (err) {
      setImportError(err instanceof Error ? err.message : "导入下载记录失败");
    } finally {
      setImporting(false);
    }
  };

  const exitSelection = () => {
    setSelectionMode(false);
    setSelectedIds(new Set());
    setDeleteOpen(false);
    setDeleteError(null);
  };

  const toggleSelectionMode = () => {
    if (selectionMode) {
      exitSelection();
    } else {
      setSelectionMode(true);
      setSelectedIds(new Set());
      setDeleteError(null);
    }
  };

  const toggleSelect = (taskId: string) => {
    setSelectedIds((previous) => {
      const next = new Set(previous);
      if (next.has(taskId)) next.delete(taskId);
      else next.add(taskId);
      return next;
    });
  };

  const toggleSelectAll = () => {
    setSelectedIds((previous) => {
      const next = new Set(previous);
      if (allSelectableSelected) {
        for (const task of selectableTasks) next.delete(task.id);
      } else {
        for (const task of selectableTasks) next.add(task.id);
      }
      return next;
    });
  };

  const openDeleteDialog = () => {
    if (selectedIds.size === 0) return;
    setDeleteFiles(false);
    setDeleteError(null);
    setDeleteOpen(true);
  };

  const handleDelete = async () => {
    const ids = Array.from(selectedIds);
    if (!ids.length || deleting) return;
    setDeleting(true);
    setDeleteError(null);
    try {
      const result = await api.deleteHistory(ids, deleteFiles);
      const canDeleteExported = Boolean(androidBridge?.deleteExportedMedia);
      let failedExported = 0;
      let removedExported = 0;
      if (deleteFiles && result.exported_locations.length > 0 && canDeleteExported) {
        for (const location of result.exported_locations) {
          try {
            if (androidBridge?.deleteExportedMedia?.(location)) removedExported += 1;
            else failedExported += 1;
          } catch {
            failedExported += 1;
          }
        }
      }
      const parts = [`已删除 ${result.deleted.length} 条下载记录`];
      if (deleteFiles) {
        if (result.deleted_dirs.length > 0) {
          parts.push(`删除 ${result.deleted_dirs.length} 个任务目录`);
        }
        if (removedExported > 0) {
          parts.push(`删除 ${removedExported} 个已导出媒体文件`);
        }
      }
      if (result.skipped.length > 0) parts.push(`跳过 ${result.skipped.length} 条进行中任务`);
      if (result.missing.length > 0) parts.push(`${result.missing.length} 条记录已不存在`);
      const hasWarning =
        result.skipped.length > 0 ||
        result.missing.length > 0 ||
        result.file_errors.length > 0 ||
        failedExported > 0;
      notify(parts.join("，"), hasWarning ? "warning" : "success");
      if (result.file_errors.length > 0) {
        notify(`部分任务目录未能删除：${result.file_errors[0]}`, "warning");
      }
      if (failedExported > 0) {
        notify(`有 ${failedExported} 个已导出媒体文件未能删除`, "warning");
      }
      setSelectedIds(new Set());
      setSelectionMode(false);
      setDeleteOpen(false);
      await refreshTasks();
    } catch (err) {
      setDeleteError(err instanceof Error ? err.message : "删除下载记录失败");
    } finally {
      setDeleting(false);
    }
  };

  return (
    <div className="page">
      <header className="page-header">
        <div>
          <div className="page-kicker">HISTORY</div>
          <h1>下载记录</h1>
          <p>查看进行中和历史下载任务，预览消息内容与媒体、下载文件，或把完整记录导入/导出备份。</p>
        </div>
        <div className="header-actions">
          <a
            className="btn btn-secondary"
            href="/api/history/export"
            download
            title="导出完整下载记录（JSON，包含全部历史任务）"
          >
            <FileJson size={15} />
            导出记录
          </a>
          <button
            type="button"
            className="btn btn-secondary"
            onClick={() => fileInputRef.current?.click()}
            title="从 JSON 文件导入下载记录"
          >
            <Upload size={15} />
            导入记录
          </button>
          <button
            type="button"
            className={`btn ${selectionMode ? "btn-primary-soft" : "btn-secondary"}`}
            onClick={toggleSelectionMode}
            disabled={tasks.length === 0 && !selectionMode}
            title={selectionMode ? "退出选择模式" : "选择要删除的下载记录"}
          >
            <Trash2 size={15} />
            {selectionMode ? "退出选择" : "选择删除"}
          </button>
          <button
            type="button"
            className="btn btn-secondary"
            onClick={() => void handleRefresh()}
            disabled={refreshing}
          >
            {refreshing ? <Loader2 size={15} className="spin" /> : <RefreshCw size={15} />}
            刷新记录
          </button>
          <input
            ref={fileInputRef}
            type="file"
            accept=".json,application/json"
            style={{ display: "none" }}
            onChange={(event) => {
              const file = event.target.files?.[0] ?? null;
              event.target.value = "";
              void handleFilePicked(file);
            }}
          />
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
          完整保留全部记录 · 支持导入/导出备份 · 最多同时下载 2 个任务
        </span>
      </div>

      {selectionMode && (
        <div className="selection-bar">
          <div className="selection-info">
            已选择 <strong>{selectedIds.size}</strong> 条记录
            {selectableTasks.length === 0 && filtered.length > 0
              ? "（当前列表中的任务正在进行，暂时不能删除）"
              : ""}
          </div>
          <div className="selection-actions">
            <button
              type="button"
              className="btn btn-sm btn-secondary"
              onClick={toggleSelectAll}
              disabled={selectableTasks.length === 0}
            >
              {allSelectableSelected ? "取消全选当前列表" : "全选当前列表"}
            </button>
            <button
              type="button"
              className="btn btn-sm btn-danger"
              onClick={openDeleteDialog}
              disabled={selectedIds.size === 0}
            >
              <Trash2 size={14} />
              删除所选（{selectedIds.size}）
            </button>
          </div>
        </div>
      )}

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
            <TaskCard
              key={task.id}
              task={task}
              selectionMode={selectionMode}
              selected={selectedIds.has(task.id)}
              onToggleSelect={selectionMode ? toggleSelect : undefined}
            />
          ))}
        </div>
      )}

      <Modal
        open={Boolean(pendingImport)}
        onClose={() => !importing && setPendingImport(null)}
        title="导入下载记录"
        subtitle={pendingImport ? `${pendingImport.name} · 共 ${pendingImport.taskCount} 条记录` : undefined}
        size="md"
        footer={
          <>
            <button
              type="button"
              className="btn btn-ghost"
              onClick={() => setPendingImport(null)}
              disabled={importing}
            >
              取消
            </button>
            <button
              type="button"
              className="btn btn-primary"
              onClick={() => void handleImport()}
              disabled={importing}
            >
              {importing ? <Loader2 size={15} className="spin" /> : <Upload size={15} />}
              {importing ? "正在导入…" : "开始导入"}
            </button>
          </>
        }
      >
        <div className="import-dialog">
          <div className="confirm-note">
            {pendingImport?.taskCount === 0
              ? "该文件没有可导入的下载记录。"
              : "导入会保留任务的消息内容、元数据、日志与导出状态；媒体文件本身不会随记录文件转移。"}
          </div>
          <div className="import-mode-list">
            <button
              type="button"
              className={`import-mode-option ${importMode === "merge" ? "active" : ""}`}
              onClick={() => setImportMode("merge")}
              disabled={importing}
            >
              <span className="import-mode-title">合并导入（推荐）</span>
              <span className="import-mode-desc">
                保留当前记录，新增文件中的记录，任务 ID 相同的重复项会自动跳过。
              </span>
            </button>
            <button
              type="button"
              className={`import-mode-option ${importMode === "replace" ? "active" : ""}`}
              onClick={() => setImportMode("replace")}
              disabled={importing || counts.active > 0}
            >
              <span className="import-mode-title">覆盖导入</span>
              <span className="import-mode-desc">
                {counts.active > 0
                  ? "当前有进行中的任务，暂时只能合并导入。"
                  : "清空当前下载记录后，仅保留导入文件中的记录。"}
              </span>
            </button>
          </div>
          {importError && (
            <div className="auth-alert auth-alert-error" role="alert">
              <XCircle size={17} />
              <div className="auth-alert-body">
                <div className="auth-alert-text">{importError}</div>
              </div>
            </div>
          )}
        </div>
      </Modal>

      <Modal
        open={deleteOpen}
        onClose={() => !deleting && setDeleteOpen(false)}
        title="删除下载记录"
        subtitle={`已选择 ${selectedIds.size} 条记录`}
        size="md"
        footer={
          <>
            <button
              type="button"
              className="btn btn-ghost"
              onClick={() => setDeleteOpen(false)}
              disabled={deleting}
            >
              取消
            </button>
            <button
              type="button"
              className={`btn ${deleteFiles ? "btn-danger" : "btn-primary"}`}
              onClick={() => void handleDelete()}
              disabled={deleting || selectedIds.size === 0}
            >
              {deleting ? <Loader2 size={15} className="spin" /> : <Trash2 size={15} />}
              {deleting
                ? "正在删除…"
                : deleteFiles
                  ? "删除记录和文件"
                  : "仅删除记录"}
            </button>
          </>
        }
      >
        <div className="delete-dialog">
          <div className="confirm-note">
            将删除选中的 {selectedIds.size} 条下载记录，删除后无法恢复。
            不勾选下方选项时，只删除下载记录，已下载到本地的文件会保留。
          </div>
          <label className="option-toggle">
            <input
              type="checkbox"
              checked={deleteFiles}
              onChange={(event) => setDeleteFiles(event.target.checked)}
              disabled={deleting}
            />
            <span className="toggle-icon">
              <Trash2 size={16} />
            </span>
            <span className="toggle-text">
              <span className="toggle-title">同时删除附带下载的内容文件</span>
              <span className="toggle-desc">
                删除这些任务的应用私有输出目录（媒体与元数据），并删除已导出到系统媒体库/下载目录的媒体文件，无法恢复。
                {selectedExportedCount > 0
                  ? ` 当前选中记录包含 ${selectedExportedCount} 个已导出媒体文件。`
                  : ""}
              </span>
            </span>
          </label>
          {deleteError && (
            <div className="auth-alert auth-alert-error" role="alert">
              <XCircle size={17} />
              <div className="auth-alert-body">
                <div className="auth-alert-text">{deleteError}</div>
              </div>
            </div>
          )}
        </div>
      </Modal>
    </div>
  );
}
