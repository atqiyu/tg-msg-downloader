import { useState, type FormEvent } from "react";
import { useNavigate } from "react-router-dom";
import {
  AlertCircle,
  CheckCircle2,
  Database,
  ExternalLink,
  Eye,
  EyeOff,
  FolderOpen,
  Hash,
  Info,
  KeyRound,
  Loader2,
  LogOut,
  Moon,
  Save,
  Server,
  ShieldCheck,
  Sun,
  UserRound,
  WifiOff,
} from "lucide-react";
import { api } from "../api";
import { getAndroidBridge } from "../android";
import { useApp } from "../AppContext";
import type { ConfigUpdate, PublicConfig } from "../types";
import { gradientFor, initialsFor } from "../format";
import { Modal } from "../components/Modal";
import { useTheme } from "../theme";

export function SettingsPage() {
  const { status, refreshStatus, logout, notify, tasks } = useApp();
  const { theme, setTheme } = useTheme();
  const androidBridge = getAndroidBridge();
  const navigate = useNavigate();
  const config = status.config;
  const activeCount = tasks.filter(
    (task) => task.status === "queued" || task.status === "running",
  ).length;

  const [apiId, setApiId] = useState(config.api_id ? String(config.api_id) : "");
  const [apiHash, setApiHash] = useState("");
  const [showHash, setShowHash] = useState(false);
  // null 表示不修改代理；字符串（含空字符串）表示显式设置/清除
  const [proxyInput, setProxyInput] = useState<string | null>(null);
  const [connections, setConnections] = useState(String(config.connections));
  const [commentsLimit, setCommentsLimit] = useState(String(config.comments_limit));
  const [outputDir, setOutputDir] = useState(config.output_dir || "output");
  const [sessionName, setSessionName] = useState(config.session || "tgmsg");
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [saved, setSaved] = useState(false);
  const [retrying, setRetrying] = useState(false);
  const [confirmLogout, setConfirmLogout] = useState(false);
  const [loggingOut, setLoggingOut] = useState(false);

  const applyConfig = (next: PublicConfig) => {
    setApiId(next.api_id ? String(next.api_id) : "");
    setApiHash("");
    setProxyInput(null);
    setConnections(String(next.connections));
    setCommentsLimit(String(next.comments_limit));
    setOutputDir(next.output_dir);
    setSessionName(next.session);
  };

  const handleSave = async (event: FormEvent) => {
    event.preventDefault();
    setError(null);
    setSaved(false);
    if (activeCount > 0) {
      setError("当前有正在进行的下载任务，请等待完成或取消后再保存配置。");
      return;
    }
    const trimmedId = apiId.trim();
    if (!/^\d+$/.test(trimmedId) || Number(trimmedId) <= 0) {
      setError("API ID 必须是正整数");
      return;
    }
    const trimmedHash = apiHash.trim();
    if (!trimmedHash && !config.api_hash_set) {
      setError("请填写 API Hash");
      return;
    }
    const connectionsNumber = Number(connections);
    if (!Number.isInteger(connectionsNumber) || connectionsNumber < 0 || connectionsNumber > 20) {
      setError("并行连接数应为 0-20 的整数（0 表示单连接关闭并行）");
      return;
    }
    const commentsNumber = Number(commentsLimit);
    if (!Number.isInteger(commentsNumber) || commentsNumber < 0) {
      setError("评论上限应为不小于 0 的整数（0 表示不限制）");
      return;
    }
    if (!outputDir.trim()) {
      setError("输出目录不能为空");
      return;
    }
    const trimmedSession = sessionName.trim();
    const sessionChanged = trimmedSession !== config.session;
    if (sessionChanged) {
      if (
        !trimmedSession ||
        trimmedSession.startsWith("~") ||
        /[\\/:]/.test(trimmedSession) ||
        trimmedSession === "." ||
        trimmedSession === ".." ||
        trimmedSession.includes("..")
      ) {
        setError("session 名称请填写数据目录内的简单名称，例如 tgmsg（不能包含路径、~、盘符或 ..）");
        return;
      }
    }

    const payload: ConfigUpdate = {
      api_id: Number(trimmedId),
      connections: connectionsNumber,
      comments_limit: commentsNumber,
      output_dir: outputDir.trim(),
    };
    if (proxyInput !== null) payload.proxy = proxyInput.trim();
    if (trimmedHash) payload.api_hash = trimmedHash;
    if (sessionChanged) payload.session = trimmedSession;

    setSaving(true);
    try {
      const next = await api.updateConfig(payload);
      applyConfig(next);
      await refreshStatus();
      setSaved(true);
      notify("设置已保存", "success");
      window.setTimeout(() => setSaved(false), 3500);
    } catch (err) {
      setError(err instanceof Error ? err.message : "保存设置失败");
    } finally {
      setSaving(false);
    }
  };

  const retryConnection = async () => {
    setRetrying(true);
    setError(null);
    try {
      const next = await refreshStatus();
      if (!next.connection_error) notify("已重新连接 Telegram", "success");
    } catch (err) {
      setError(err instanceof Error ? err.message : "重试连接失败");
    } finally {
      setRetrying(false);
    }
  };

  const handleLogout = async () => {
    setLoggingOut(true);
    try {
      await logout();
      setConfirmLogout(false);
      navigate("/");
    } catch (err) {
      notify(err instanceof Error ? err.message : "退出登录失败", "error");
    } finally {
      setLoggingOut(false);
    }
  };

  const user = status.user;
  const dirty =
    apiId !== (config.api_id ? String(config.api_id) : "") ||
    apiHash.trim() !== "" ||
    proxyInput !== null ||
    connections !== String(config.connections) ||
    commentsLimit !== String(config.comments_limit) ||
    outputDir !== config.output_dir ||
    sessionName !== config.session;

  return (
    <div className="page">
      <header className="page-header">
        <div>
          <div className="page-kicker">SETTINGS</div>
          <h1>设置</h1>
          <p>管理 Telegram API 凭证、网络代理、并行下载与本地存储位置。</p>
        </div>
        <div className="header-actions">
          <button
            type="submit"
            form="settings-form"
            className="btn btn-primary"
            disabled={saving || activeCount > 0}
          >
            {saving ? <Loader2 size={16} className="spin" /> : <Save size={16} />}
            {saving ? "正在保存…" : dirty ? "保存更改" : "保存设置"}
          </button>
        </div>
      </header>

      {status.connection_error && (
        <div className="error-panel">
          <WifiOff size={20} />
          <div>
            <div className="error-panel-title">当前 Telegram 连接异常</div>
            <div className="error-panel-text">{status.connection_error}</div>
          </div>
          <button
            type="button"
            className="btn btn-secondary btn-sm"
            onClick={() => void retryConnection()}
            disabled={retrying}
          >
            {retrying ? <Loader2 size={14} className="spin" /> : null}
            重试连接
          </button>
        </div>
      )}

      {activeCount > 0 && (
        <div className="warning-panel">
          <Info size={18} />
          <div>
            当前有 <strong>{activeCount}</strong> 个正在进行的下载任务。修改配置会重建 Telegram
            连接，请等待任务完成或取消后再保存。
          </div>
        </div>
      )}

      <section className="settings-card appearance-card">
        <div className="settings-card-head">
          <div className="settings-icon settings-icon-violet">
            {theme === "dark" ? <Moon size={19} /> : <Sun size={19} />}
          </div>
          <div>
            <h2>外观主题</h2>
            <p>切换深色 / 浅色主题，立即生效并保存到本机；Android 端会同步系统栏与页面背景。</p>
          </div>
        </div>
        <div className="theme-choice-row" role="group" aria-label="主题选择">
          <button
            type="button"
            className={`theme-choice ${theme === "dark" ? "active" : ""}`}
            onClick={() => setTheme("dark")}
            aria-pressed={theme === "dark"}
          >
            <Moon size={18} />
            <span>
              <strong>深色主题</strong>
              <small>暗光环境更舒适，默认主题</small>
            </span>
          </button>
          <button
            type="button"
            className={`theme-choice ${theme === "light" ? "active" : ""}`}
            onClick={() => setTheme("light")}
            aria-pressed={theme === "light"}
          >
            <Sun size={18} />
            <span>
              <strong>浅色主题</strong>
              <small>明亮环境更清晰</small>
            </span>
          </button>
        </div>
      </section>

      <form id="settings-form" className="settings-form" onSubmit={handleSave}>
        <section className="settings-card">
          <div className="settings-card-head">
            <div className="settings-icon">
              <KeyRound size={19} />
            </div>
            <div>
              <h2>Telegram API 凭证</h2>
              <p>来自 my.telegram.org/apps，只保存在本机 config.yaml 中。</p>
            </div>
          </div>
          <div className="settings-grid two">
            <label className="field">
              <span className="field-label">API ID</span>
              <input
                className="input"
                inputMode="numeric"
                value={apiId}
                onChange={(event) => setApiId(event.target.value)}
                placeholder="例如 123456"
                spellCheck={false}
                autoComplete="off"
              />
            </label>
            <label className="field">
              <span className="field-label">
                API Hash
                {config.api_hash_set && (
                  <span className="field-label-note">当前 {config.api_hash_masked}</span>
                )}
              </span>
              <div className="input-with-icon">
                <input
                  className="input"
                  type={showHash ? "text" : "password"}
                  value={apiHash}
                  onChange={(event) => setApiHash(event.target.value)}
                  placeholder={config.api_hash_set ? "留空则保持不变" : "32 位 API Hash"}
                  spellCheck={false}
                  autoComplete="off"
                />
                <button
                  type="button"
                  className="input-action"
                  onClick={() => setShowHash((value) => !value)}
                  aria-label={showHash ? "隐藏 API Hash" : "显示 API Hash"}
                  tabIndex={-1}
                >
                  {showHash ? <EyeOff size={16} /> : <Eye size={16} />}
                </button>
              </div>
              <span className="field-hint">出于安全考虑不回显完整 Hash；留空表示不修改。</span>
            </label>
          </div>
          <div className="settings-helper">
            <a href="https://my.telegram.org/apps" target="_blank" rel="noreferrer" className="link">
              前往 my.telegram.org/apps 管理 API 凭证
              <ExternalLink size={13} />
            </a>
          </div>
        </section>

        <section className="settings-card">
          <div className="settings-card-head">
            <div className="settings-icon settings-icon-cyan">
              <Server size={19} />
            </div>
            <div>
              <h2>网络与下载</h2>
              <p>Telethon 不会自动读取系统代理；直连超时时请填写本地代理地址。</p>
            </div>
          </div>
          <div className="settings-grid">
            <label className="field">
              <span className="field-label">
                代理地址 <span className="field-optional">可选</span>
              </span>
              <input
                className="input"
                value={proxyInput ?? ""}
                onChange={(event) => setProxyInput(event.target.value)}
                placeholder={
                  config.proxy_set
                    ? `当前：${config.proxy_masked}（留空保持不变）`
                    : "socks5://127.0.0.1:7897（留空表示直连）"
                }
                spellCheck={false}
                autoComplete="off"
              />
              <span className="field-hint">
                当前：{config.proxy_set ? config.proxy_masked : "直连（不使用代理）"}
                {config.proxy_has_auth ? "（含认证信息，已隐藏）" : ""}。留空保持不变；
                支持 socks5://、socks5h://、socks4://、http://、https://，可带用户名密码。
              </span>
              <div className="preset-row">
                <button
                  type="button"
                  className="preset-chip"
                  onClick={() => setProxyInput("")}
                >
                  直连（不使用代理）
                </button>
                <button
                  type="button"
                  className="preset-chip"
                  onClick={() => setProxyInput("socks5://127.0.0.1:7897")}
                >
                  Clash Verge · 7897
                </button>
                <button
                  type="button"
                  className="preset-chip"
                  onClick={() => setProxyInput("socks5://127.0.0.1:10808")}
                >
                  v2rayN · 10808
                </button>
                {proxyInput !== null && (
                  <span className="preset-pending">
                    待保存：{proxyInput.trim() || "直连（清除代理）"}
                  </span>
                )}
              </div>
            </label>
          </div>
          <div className="settings-grid two">
            <label className="field">
              <span className="field-label">并行下载连接数</span>
              <input
                className="input"
                type="number"
                min={0}
                max={20}
                value={connections}
                onChange={(event) => setConnections(event.target.value)}
              />
              <span className="field-hint">
                0 表示关闭并行、使用 Telethon 原生单连接；2-20 启用多连接并行，默认 8。
              </span>
            </label>
            <label className="field">
              <span className="field-label">默认评论上限</span>
              <input
                className="input"
                type="number"
                min={0}
                value={commentsLimit}
                onChange={(event) => setCommentsLimit(event.target.value)}
              />
              <span className="field-hint">仅导出评论时生效；0 表示不限制条数。</span>
            </label>
          </div>
        </section>

        <section className="settings-card">
          <div className="settings-card-head">
            <div className="settings-icon settings-icon-green">
              <FolderOpen size={19} />
            </div>
            <div>
              <h2>存储与会话</h2>
              <p>下载结果按「聊天标识 / 消息 ID」分目录保存，会话文件用于保持登录状态。</p>
            </div>
          </div>
          <div className="settings-grid two">
            <label className="field">
              <span className="field-label">输出目录</span>
              <input
                className="input"
                value={outputDir}
                onChange={(event) => setOutputDir(event.target.value)}
                placeholder="output 或绝对路径如 D:/tg-downloads"
                spellCheck={false}
                autoComplete="off"
              />
              <span className="field-hint">
                相对路径以数据目录为基准，当前解析为 <code className="inline-code">{config.output_dir_resolved}</code>
              </span>
            </label>
            <label className="field">
              <span className="field-label">Session 名称</span>
              <input
                className="input"
                value={sessionName}
                onChange={(event) => setSessionName(event.target.value)}
                placeholder="tgmsg"
                spellCheck={false}
                autoComplete="off"
              />
              <span className="field-hint">
                实际文件：<code className="inline-code">{config.session_path}</code>
              </span>
            </label>
          </div>
          <div className="path-list">
            <div className="path-row">
              <Database size={15} />
              <span className="path-label">数据目录</span>
              <code className="inline-code">{config.data_dir}</code>
            </div>
            <div className="path-row">
              <KeyRound size={15} />
              <span className="path-label">配置文件</span>
              <code className="inline-code">{config.config_path}</code>
            </div>
            <div className="path-row">
              <Hash size={15} />
              <span className="path-label">版本</span>
              <code className="inline-code">tg-msg-downloader Web v{status.version}</code>
            </div>
            {androidBridge && (
              <div className="path-row path-row-note">
                <Info size={15} />
                <span className="path-label">Android</span>
                <span className="path-note">
                  容器内路径 /mnt/tgmsg-data 对应应用私有存储，可在系统文件管理器或 MT 管理器的「TGMsg 容器存储」中访问；配置查看/导出和下载记录导入导出见 Android 工具与下载记录页。
                </span>
              </div>
            )}
          </div>
        </section>

        {error && (
          <div className="auth-alert auth-alert-error" role="alert">
            <AlertCircle size={18} />
            <div className="auth-alert-body">
              <div className="auth-alert-text">{error}</div>
            </div>
          </div>
        )}
        {saved && (
          <div className="auth-alert auth-alert-success" role="status">
            <CheckCircle2 size={18} />
            <div className="auth-alert-body">
              <div className="auth-alert-text">设置已保存并生效</div>
            </div>
          </div>
        )}

        <div className="settings-save-row">
          <div className="form-hint">
            <ShieldCheck size={14} />
            配置写入本机 config.yaml；凭证与 session 已加入 .gitignore
          </div>
          <button
            type="submit"
            className="btn btn-primary"
            disabled={saving || activeCount > 0}
          >
            {saving ? <Loader2 size={16} className="spin" /> : <Save size={16} />}
            {saving ? "正在保存并重新连接…" : "保存设置"}
          </button>
        </div>
      </form>

      <section className="settings-card account-card">
        <div className="settings-card-head">
          <div className="settings-icon settings-icon-violet">
            <UserRound size={19} />
          </div>
          <div>
            <h2>当前账号</h2>
            <p>登录状态保存在本地 session 文件中。</p>
          </div>
        </div>
        <div className="account-row">
          <div
            className="avatar avatar-lg"
            style={{ background: gradientFor(user?.id ?? user?.name ?? "tg") }}
          >
            {initialsFor(user?.name || user?.username || "TG")}
          </div>
          <div className="account-meta">
            <div className="account-name">{user?.name || "Telegram 用户"}</div>
            <div className="account-sub">
              {user?.username ? `@${user.username}` : "未设置用户名"} · ID {user?.id ?? "—"}
            </div>
            <div className="account-status">
              <span className="pulse-dot" />
              已连接 Telegram
            </div>
          </div>
          <button
            type="button"
            className="btn btn-danger-ghost"
            onClick={() => setConfirmLogout(true)}
          >
            <LogOut size={15} />
            退出登录
          </button>
        </div>
      </section>

      <Modal
        open={confirmLogout}
        onClose={() => !loggingOut && setConfirmLogout(false)}
        title="退出当前账号？"
        subtitle="将注销 Telegram 登录并清除本地 session 文件，下次需要重新输入验证码。"
        size="sm"
        footer={
          <>
            <button
              type="button"
              className="btn btn-ghost"
              onClick={() => setConfirmLogout(false)}
              disabled={loggingOut}
            >
              取消
            </button>
            <button
              type="button"
              className="btn btn-danger"
              onClick={() => void handleLogout()}
              disabled={loggingOut}
            >
              {loggingOut ? "正在退出…" : "退出登录"}
            </button>
          </>
        }
      >
        <div className="confirm-note">已下载的文件会保留在输出目录中，不会被删除。</div>
      </Modal>
    </div>
  );
}
