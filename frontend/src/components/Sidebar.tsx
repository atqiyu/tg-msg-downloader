import { useState } from "react";
import { NavLink, useNavigate } from "react-router-dom";
import {
  Download,
  History,
  LogOut,
  MessagesSquare,
  Moon,
  Settings,
  Sun,
  Wifi,
  Wrench,
} from "lucide-react";
import { useApp } from "../AppContext";
import { getAndroidBridge } from "../android";
import { gradientFor, initialsFor } from "../format";
import { Brand } from "./Logo";
import { Modal } from "./Modal";
import { useTheme } from "../theme";

const NAV_ITEMS = [
  { to: "/", label: "下载消息", icon: Download, end: true },
  { to: "/chats", label: "聊天浏览", icon: MessagesSquare, end: false },
  { to: "/history", label: "下载记录", icon: History, end: false },
  { to: "/settings", label: "设置", icon: Settings, end: false },
];

export function Sidebar() {
  const { status, tasks, logout, notify } = useApp();
  const navigate = useNavigate();
  const androidBridge = getAndroidBridge();
  const { theme, toggleTheme } = useTheme();
  const [confirming, setConfirming] = useState(false);
  const [loggingOut, setLoggingOut] = useState(false);
  const activeCount = tasks.filter(
    (task) => task.status === "queued" || task.status === "running",
  ).length;
  const user = status.user;

  const handleLogout = async () => {
    setLoggingOut(true);
    try {
      await logout();
      setConfirming(false);
      navigate("/");
    } catch (err) {
      notify(err instanceof Error ? err.message : "退出登录失败", "error");
    } finally {
      setLoggingOut(false);
    }
  };

  return (
    <>
      <aside className="sidebar">
        <div className="sidebar-top">
          <Brand />
          <span className="beta-badge">WEB</span>
        </div>

        <nav className="nav" aria-label="主导航">
          <div className="nav-section-label">工作台</div>
          {NAV_ITEMS.map((item) => {
            const Icon = item.icon;
            return (
              <NavLink
                key={item.to}
                to={item.to}
                end={item.end}
                className={({ isActive }) => `nav-item ${isActive ? "active" : ""}`}
              >
                <Icon size={18} />
                <span>{item.label}</span>
                {item.to === "/history" && activeCount > 0 && (
                  <span className="nav-badge">{activeCount}</span>
                )}
              </NavLink>
            );
          })}
          {androidBridge && (
            <button
              type="button"
              className="nav-item nav-item-button android-tools-nav"
              onClick={() => androidBridge.openMenu()}
            >
              <Wrench size={18} />
              <span>Android 工具</span>
            </button>
          )}
          <button
            type="button"
            className="nav-item nav-item-button theme-toggle-nav"
            onClick={toggleTheme}
            title={theme === "dark" ? "切换到浅色主题" : "切换到深色主题"}
          >
            {theme === "dark" ? <Sun size={18} /> : <Moon size={18} />}
            <span>{theme === "dark" ? "浅色模式" : "深色模式"}</span>
          </button>
        </nav>

        <div className="sidebar-spacer" />

        <div className={`sidebar-card ${status.connection_error ? "sidebar-card-error" : ""}`}>
          <div className="sidebar-card-row">
            <Wifi size={15} />
            <span>{status.connection_error ? "Telegram 连接异常" : "Telegram 已连接"}</span>
            <span className={`pulse-dot ${status.connection_error ? "pulse-dot-danger" : ""}`} />
          </div>
          <div className="sidebar-card-meta">
            {status.connection_error
              ? "请在「设置」中检查网络与代理"
              : `${status.config.proxy_enabled ? "通过代理连接" : "直连模式"} · v${status.version}`}
          </div>
        </div>

        <div className="user-card">
          <div
            className="avatar avatar-sm"
            style={{ background: gradientFor(user?.id ?? user?.name ?? "tg") }}
          >
            {initialsFor(user?.name || user?.username || "TG")}
          </div>
          <div className="user-meta">
            <div className="user-name">{user?.name || "Telegram 用户"}</div>
            <div className="user-handle">
              {user?.username ? `@${user.username}` : `ID ${user?.id ?? "—"}`}
            </div>
          </div>
          <button
            type="button"
            className="icon-btn"
            onClick={() => setConfirming(true)}
            title="退出登录"
            aria-label="退出登录"
          >
            <LogOut size={17} />
          </button>
        </div>
      </aside>

      <Modal
        open={confirming}
        onClose={() => !loggingOut && setConfirming(false)}
        title="退出当前账号？"
        subtitle="将注销 Telegram 登录并清除本地 session 文件，下次需要重新输入验证码。"
        size="sm"
        footer={
          <>
            <button
              type="button"
              className="btn btn-ghost"
              onClick={() => setConfirming(false)}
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
        <div className="confirm-note">
          已下载的文件会保留在输出目录中，不会被删除。
        </div>
      </Modal>
    </>
  );
}
