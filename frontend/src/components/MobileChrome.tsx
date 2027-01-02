import { NavLink } from "react-router-dom";
import {
  Download,
  History,
  MessagesSquare,
  Moon,
  Settings,
  Sun,
  Wrench,
} from "lucide-react";
import { getAndroidBridge } from "../android";
import { useApp } from "../AppContext";
import { useTheme } from "../theme";
import { LogoMark } from "./Logo";

const TABS = [
  { to: "/", label: "下载", icon: Download, end: true },
  { to: "/chats", label: "聊天", icon: MessagesSquare, end: false },
  { to: "/history", label: "记录", icon: History, end: false },
  { to: "/settings", label: "设置", icon: Settings, end: false },
];

export function MobileTopBar() {
  const { theme, toggleTheme } = useTheme();
  const androidBridge = getAndroidBridge();
  const nextLabel = theme === "dark" ? "切换到浅色主题" : "切换到深色主题";

  return (
    <header className="mobile-topbar">
      <div className="mobile-brand">
        <LogoMark size={28} />
        <span className="mobile-brand-name">TG Message Downloader</span>
      </div>
      <div className="mobile-topbar-actions">
        <button
          type="button"
          className="icon-btn mobile-icon-btn"
          onClick={toggleTheme}
          aria-label={nextLabel}
          title={nextLabel}
        >
          {theme === "dark" ? <Sun size={19} /> : <Moon size={19} />}
        </button>
        {androidBridge && (
          <button
            type="button"
            className="icon-btn mobile-icon-btn"
            onClick={() => androidBridge.openMenu()}
            aria-label="Android 工具"
            title="Android 工具"
          >
            <Wrench size={19} />
          </button>
        )}
      </div>
    </header>
  );
}

export function MobileTabBar() {
  const { tasks } = useApp();
  const activeCount = tasks.filter(
    (task) => task.status === "queued" || task.status === "running",
  ).length;

  return (
    <nav className="mobile-tabbar" aria-label="主导航">
      {TABS.map((item) => {
        const Icon = item.icon;
        return (
          <NavLink
            key={item.to}
            to={item.to}
            end={item.end}
            className={({ isActive }) => `mobile-tab ${isActive ? "active" : ""}`}
          >
            <span className="mobile-tab-icon">
              <Icon size={21} />
              {item.to === "/history" && activeCount > 0 && (
                <span className="mobile-tab-badge">{activeCount}</span>
              )}
            </span>
            <span>{item.label}</span>
          </NavLink>
        );
      })}
    </nav>
  );
}
