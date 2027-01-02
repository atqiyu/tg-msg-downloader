import { useState, type FormEvent } from "react";
import {
  AlertCircle,
  ArrowLeft,
  ArrowRight,
  CheckCircle2,
  ExternalLink,
  Eye,
  EyeOff,
  Film,
  Images,
  KeyRound,
  Link2,
  Loader2,
  LockKeyhole,
  MessageSquareText,
  Moon,
  Phone,
  RefreshCw,
  Server,
  ShieldCheck,
  Smartphone,
  Sun,
  WifiOff,
  Wrench,
  Zap,
} from "lucide-react";
import { api } from "../api";
import { getAndroidBridge } from "../android";
import type { AppStatus, ConfigUpdate } from "../types";
import { LogoMark } from "./Logo";
import { useTheme } from "../theme";

interface AuthScreenProps {
  status: AppStatus;
  refreshStatus: () => Promise<AppStatus>;
}

type Step = "config" | "phone" | "code" | "password";

const FEATURES = [
  { icon: Link2, title: "精准定位", text: "消息链接、用户名或聊天 ID + 消息 ID 均可直达" },
  { icon: Film, title: "多画质视频", text: "原始文件，或 1080p / 720p / 480p 备用版本" },
  { icon: Images, title: "相册与评论", text: "一键保存同组相册、频道评论和完整元数据" },
  { icon: Zap, title: "高速下载", text: "cryptg 硬件级解密 + 多连接并行传输" },
];

export function AuthScreen({ status, refreshStatus }: AuthScreenProps) {
  const androidBridge = getAndroidBridge();
  const { theme, toggleTheme } = useTheme();
  const initialStep: Step = !status.configured
    ? "config"
    : status.password_required
      ? "password"
      : status.pending_phone
        ? "code"
        : "phone";

  const [step, setStep] = useState<Step>(initialStep);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const [apiId, setApiId] = useState(
    status.config.api_id ? String(status.config.api_id) : "",
  );
  const [apiHash, setApiHash] = useState("");
  const [showHash, setShowHash] = useState(false);
  // null 表示“保持现有代理不变”；字符串（含空字符串）表示用户显式设置/清除代理
  const [proxyInput, setProxyInput] = useState<string | null>(null);

  const [phone, setPhone] = useState(status.pending_phone || "");
  const [pendingPhone, setPendingPhone] = useState(status.pending_phone || "");
  const [code, setCode] = useState("");
  const [password, setPassword] = useState("");
  const [showPassword, setShowPassword] = useState(false);

  const [networkOpen, setNetworkOpen] = useState(false);
  const [networkProxy, setNetworkProxy] = useState("");

  const messageOf = (err: unknown) =>
    err instanceof Error ? err.message : "操作失败，请稍后重试";

  const saveConfig = async (event: FormEvent) => {
    event.preventDefault();
    setError(null);
    setNotice(null);
    const trimmedId = apiId.trim();
    const idNumber = Number(trimmedId);
    if (!/^\d+$/.test(trimmedId) || !Number.isSafeInteger(idNumber) || idNumber <= 0) {
      setError("API ID 应为 my.telegram.org 提供的纯数字 ID");
      return;
    }
    const trimmedHash = apiHash.trim();
    if (!trimmedHash && !status.config.api_hash_set) {
      setError("请填写 API Hash");
      return;
    }
    const payload: ConfigUpdate = { api_id: idNumber };
    if (proxyInput !== null) payload.proxy = proxyInput.trim();
    if (trimmedHash) payload.api_hash = trimmedHash;

    setBusy(true);
    try {
      await api.updateConfig(payload);
      setApiHash("");
      setProxyInput(null);
      const next = await refreshStatus();
      if (!next.configured) {
        setError(next.config_error || "配置校验失败，请检查填写内容");
        setStep("config");
        return;
      }
      setStep(next.password_required ? "password" : next.pending_phone ? "code" : "phone");
      if (!next.connection_error) {
        setNotice(next.authorized ? null : "配置已保存，可以发送验证码了");
      }
    } catch (err) {
      setError(messageOf(err));
    } finally {
      setBusy(false);
    }
  };

  const saveNetwork = async (event?: FormEvent, overrideProxy?: string) => {
    event?.preventDefault();
    setError(null);
    setNotice(null);
    const value = overrideProxy !== undefined ? overrideProxy : networkProxy.trim();
    if (overrideProxy === undefined && !value) {
      setError("请输入代理地址，或点击「清除代理（直连）」");
      return;
    }
    setBusy(true);
    try {
      await api.updateConfig({ proxy: value });
      setNetworkProxy("");
      setNetworkOpen(false);
      const next = await refreshStatus();
      if (!next.configured) {
        setError(next.config_error || "配置校验失败，请检查网络设置");
        setStep("config");
        return;
      }
      let nextNotice = "网络设置已保存，连接恢复正常";
      if (next.password_required) {
        setStep("password");
      } else if (next.pending_phone) {
        setStep("code");
      } else {
        if (step === "code" || step === "password") {
          nextNotice = "网络设置已保存，请重新发送验证码";
        }
        setStep("phone");
        setPendingPhone("");
      }
      if (!next.connection_error) {
        setNotice(nextNotice);
      }
    } catch (err) {
      setError(messageOf(err));
    } finally {
      setBusy(false);
    }
  };

  const requestCode = async (event?: FormEvent) => {
    event?.preventDefault();
    setError(null);
    setNotice(null);
    const cleaned = phone.replace(/[\s\-()]/g, "");
    if (!/^\+\d{6,15}$/.test(cleaned)) {
      setError("请输入国际格式手机号，例如 +8613800138000");
      return;
    }
    setBusy(true);
    try {
      const result = await api.sendCode(cleaned);
      if (result.authorized) {
        await refreshStatus();
        return;
      }
      const targetPhone = result.phone || cleaned;
      setPendingPhone(targetPhone);
      setPhone(targetPhone);
      setCode("");
      setStep("code");
      setNotice(`验证码已发送至 ${targetPhone}，请在 Telegram 客户端中查看`);
    } catch (err) {
      setError(messageOf(err));
    } finally {
      setBusy(false);
    }
  };

  const resendCode = async () => {
    setError(null);
    setNotice(null);
    setBusy(true);
    try {
      const result = await api.sendCode(pendingPhone);
      if (result.authorized) {
        await refreshStatus();
        return;
      }
      setNotice(`验证码已重新发送至 ${result.phone || pendingPhone}`);
    } catch (err) {
      setError(messageOf(err));
    } finally {
      setBusy(false);
    }
  };

  const verifyCode = async (event: FormEvent) => {
    event.preventDefault();
    setError(null);
    setNotice(null);
    if (!code.trim()) {
      setError("请输入验证码");
      return;
    }
    setBusy(true);
    try {
      const result = await api.verifyCode(code.trim());
      if (result.password_required) {
        setPassword("");
        setStep("password");
        setNotice("该账号开启了两步验证，请输入密码");
      } else {
        await refreshStatus();
      }
    } catch (err) {
      setError(messageOf(err));
    } finally {
      setBusy(false);
    }
  };

  const verifyPassword = async (event: FormEvent) => {
    event.preventDefault();
    setError(null);
    setNotice(null);
    if (!password) {
      setError("请输入两步验证密码");
      return;
    }
    setBusy(true);
    try {
      await api.verifyPassword(password);
      await refreshStatus();
    } catch (err) {
      setError(messageOf(err));
    } finally {
      setBusy(false);
    }
  };

  const retryConnection = async () => {
    setError(null);
    setNotice(null);
    setBusy(true);
    try {
      const next = await refreshStatus();
      if (!next.connection_error) setNotice("已连接 Telegram");
    } catch (err) {
      setError(messageOf(err));
    } finally {
      setBusy(false);
    }
  };

  const goConfig = () => {
    setStep("config");
    setError(null);
    setNotice(null);
    setApiId(status.config.api_id ? String(status.config.api_id) : apiId);
    setProxyInput(null);
    setApiHash("");
    setNetworkOpen(false);
  };

  const goPhone = () => {
    setStep("phone");
    setError(null);
    setNotice("请重新输入手机号并发送验证码");
    setCode("");
    setPassword("");
    setPendingPhone("");
  };

  const eyebrow =
    step === "config"
      ? "开始使用"
      : step === "phone"
        ? "登录 1 / 2"
        : step === "code"
          ? "登录 2 / 2"
          : "两步验证";
  const title =
    step === "config"
      ? "连接你的 Telegram"
      : step === "phone"
        ? "输入手机号"
        : step === "code"
          ? "输入验证码"
          : "输入两步验证密码";
  const subtitle =
    step === "config"
      ? "填写 Telegram API 凭证，之后即可完成验证码登录。"
      : step === "phone"
        ? "我们会向你的 Telegram 客户端发送一条包含验证码的消息。"
        : step === "code"
          ? `验证码已发送至 ${pendingPhone || "你的手机号"}，请在 Telegram 中查看。`
          : "该账号启用了两步验证（2FA），请输入你的 Telegram 两步验证密码。";

  return (
    <div className="auth-page">
      <div className="auth-top-actions">
        <button
          type="button"
          className="auth-android-fab"
          onClick={toggleTheme}
          title={theme === "dark" ? "切换到浅色主题" : "切换到深色主题"}
        >
          {theme === "dark" ? <Sun size={14} /> : <Moon size={14} />}
          <span>{theme === "dark" ? "浅色" : "深色"}</span>
        </button>
        {androidBridge && (
          <button
            type="button"
            className="auth-android-fab"
            onClick={() => androidBridge.openMenu()}
            title="Android 工具"
          >
            <Wrench size={14} />
            <span>工具</span>
          </button>
        )}
      </div>
      <div className="aurora aurora-one" />
      <div className="aurora aurora-two" />
      <div className="auth-grid">
        <section className="auth-hero">
          <div className="auth-brand">
            <LogoMark size={44} />
            <div>
              <div className="auth-brand-name">TG Message</div>
              <div className="auth-brand-sub">Telegram 消息下载器 · WebUI</div>
            </div>
          </div>
          <h1>
            把 Telegram 消息，
            <br />
            <span>完整带到本地。</span>
          </h1>
          <p className="auth-hero-lead">
            浏览聊天、按消息 ID 下载文本、原始媒体、相册和评论，
            所有凭证与文件都只保存在本机。
          </p>
          <div className="auth-features">
            {FEATURES.map((feature) => {
              const Icon = feature.icon;
              return (
                <div className="auth-feature" key={feature.title}>
                  <div className="auth-feature-icon">
                    <Icon size={19} />
                  </div>
                  <div>
                    <div className="auth-feature-title">{feature.title}</div>
                    <div className="auth-feature-text">{feature.text}</div>
                  </div>
                </div>
              );
            })}
          </div>
          <div className="auth-hero-foot">
            <ShieldCheck size={15} />
            本地运行 · 凭证不离开本机 · 开源透明
          </div>
        </section>

        <section className="auth-panel-wrap">
          <div className="auth-card">
            <div className="auth-card-head">
              <div className="auth-eyebrow">{eyebrow}</div>
              <h2>{title}</h2>
              <p>{subtitle}</p>
            </div>

            {status.connection_error && step !== "config" && (
              <div className="auth-alert auth-alert-error">
                <WifiOff size={18} />
                <div className="auth-alert-body">
                  <div className="auth-alert-title">连接 Telegram 失败</div>
                  <div className="auth-alert-text">{status.connection_error}</div>
                  <div className="auth-alert-actions">
                    <button
                      type="button"
                      className="btn btn-sm btn-ghost"
                      onClick={() => void retryConnection()}
                      disabled={busy}
                    >
                      <RefreshCw size={14} />
                      重试连接
                    </button>
                    <button
                      type="button"
                      className="btn btn-sm btn-ghost"
                      onClick={() => setNetworkOpen((open) => !open)}
                    >
                      <Server size={14} />
                      {networkOpen ? "收起网络设置" : "网络设置"}
                    </button>
                  </div>
                </div>
              </div>
            )}

            {networkOpen && step !== "config" && (
              <form className="network-inline" onSubmit={(event) => void saveNetwork(event)}>
                <label className="field">
                  <span className="field-label">代理地址</span>
                  <input
                    className="input"
                    value={networkProxy}
                    onChange={(event) => setNetworkProxy(event.target.value)}
                    placeholder={
                      status.config.proxy_set
                        ? `当前：${status.config.proxy_masked}，输入新的代理地址`
                        : "socks5://127.0.0.1:7897（留空表示直连）"
                    }
                    spellCheck={false}
                    autoComplete="off"
                  />
                  <span className="field-hint">
                    支持 socks5://、socks4://、http://，可带用户名密码。保存后会自动重新连接。
                  </span>
                </label>
                <div className="network-inline-actions">
                  <button
                    type="submit"
                    className="btn btn-secondary btn-sm"
                    disabled={busy || !networkProxy.trim()}
                  >
                    {busy ? <Loader2 size={14} className="spin" /> : <CheckCircle2 size={14} />}
                    保存代理
                  </button>
                  {status.config.proxy_enabled && (
                    <button
                      type="button"
                      className="btn btn-ghost btn-sm"
                      onClick={() => void saveNetwork(undefined, "")}
                      disabled={busy}
                    >
                      清除代理（直连）
                    </button>
                  )}
                </div>
              </form>
            )}

            {step === "config" &&
              status.config_error &&
              !status.config_error.includes("缺少 Telegram API 凭证") && (
                <div className="auth-alert auth-alert-error" role="alert">
                  <AlertCircle size={18} />
                  <div className="auth-alert-body">
                    <div className="auth-alert-title">当前配置存在问题</div>
                    <div className="auth-alert-text">{status.config_error}</div>
                  </div>
                </div>
              )}

            {error && (
              <div className="auth-alert auth-alert-error" role="alert">
                <AlertCircle size={18} />
                <div className="auth-alert-body">
                  <div className="auth-alert-text">{error}</div>
                </div>
              </div>
            )}
            {notice && (
              <div className="auth-alert auth-alert-success" role="status">
                <CheckCircle2 size={18} />
                <div className="auth-alert-body">
                  <div className="auth-alert-text">{notice}</div>
                </div>
              </div>
            )}

            {step === "config" && (
              <form className="auth-form" onSubmit={saveConfig}>
                <label className="field">
                  <span className="field-label">API ID</span>
                  <div className="input-with-icon">
                    <KeyRound size={16} />
                    <input
                      className="input"
                      inputMode="numeric"
                      value={apiId}
                      onChange={(event) => setApiId(event.target.value)}
                      placeholder="例如 123456"
                      autoFocus
                      autoComplete="off"
                      spellCheck={false}
                    />
                  </div>
                </label>
                <label className="field">
                  <span className="field-label">
                    API Hash
                    {status.config.api_hash_set && (
                      <span className="field-label-note">
                        已保存 {status.config.api_hash_masked}，留空保持不变
                      </span>
                    )}
                  </span>
                  <div className="input-with-icon">
                    <LockKeyhole size={16} />
                    <input
                      className="input"
                      type={showHash ? "text" : "password"}
                      value={apiHash}
                      onChange={(event) => setApiHash(event.target.value)}
                      placeholder={status.config.api_hash_set ? "留空则保持不变" : "32 位 API Hash"}
                      autoComplete="off"
                      spellCheck={false}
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
                </label>
                <label className="field">
                  <span className="field-label">
                    代理地址 <span className="field-optional">可选</span>
                  </span>
                  <div className="input-with-icon">
                    <Server size={16} />
                    <input
                      className="input"
                      value={proxyInput ?? ""}
                      onChange={(event) => setProxyInput(event.target.value)}
                      placeholder={
                        status.config.proxy_set
                          ? `当前：${status.config.proxy_masked}（留空保持不变）`
                          : "socks5://127.0.0.1:7897"
                      }
                      spellCheck={false}
                      autoComplete="off"
                    />
                  </div>
                  <span className="field-hint">
                    当前：{status.config.proxy_enabled ? status.config.proxy_masked : "直连（不使用代理）"}。
                    留空保持不变；直连超时时填写代理，Clash Verge 混合端口通常为 socks5://127.0.0.1:7897。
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
                  </div>
                </label>

                <div className="auth-helper-row">
                  <span>还没有 API 凭证？</span>
                  <a
                    href="https://my.telegram.org/apps"
                    target="_blank"
                    rel="noreferrer"
                    className="link"
                  >
                    前往 my.telegram.org/apps 申请
                    <ExternalLink size={13} />
                  </a>
                </div>

                <button type="submit" className="btn btn-primary btn-block" disabled={busy}>
                  {busy ? <Loader2 size={17} className="spin" /> : <ArrowRight size={17} />}
                  {busy ? "正在保存并测试连接…" : "保存并继续"}
                </button>
              </form>
            )}

            {step === "phone" && (
              <form className="auth-form" onSubmit={requestCode}>
                <label className="field">
                  <span className="field-label">手机号（含国家区号）</span>
                  <div className="input-with-icon">
                    <Smartphone size={16} />
                    <input
                      className="input"
                      value={phone}
                      onChange={(event) => setPhone(event.target.value)}
                      placeholder="+8613800138000"
                      inputMode="tel"
                      autoComplete="tel"
                      autoFocus
                    />
                  </div>
                  <span className="field-hint">
                    例如中国大陆手机号填写 +86 开头，必须包含国际区号。
                  </span>
                </label>
                <button type="submit" className="btn btn-primary btn-block" disabled={busy}>
                  {busy ? <Loader2 size={17} className="spin" /> : <Phone size={17} />}
                  {busy ? "正在发送验证码…" : "发送验证码"}
                </button>
                <div className="auth-links-row">
                  <button type="button" className="text-btn" onClick={goConfig}>
                    <ArrowLeft size={14} />
                    修改 API / 代理设置
                  </button>
                  <span className="auth-mini-meta">
                    {status.config.proxy_enabled ? "代理已启用" : "当前直连"} · API {status.config.api_id}
                  </span>
                </div>
              </form>
            )}

            {step === "code" && (
              <form className="auth-form" onSubmit={verifyCode}>
                <label className="field">
                  <span className="field-label">登录验证码</span>
                  <div className="input-with-icon">
                    <MessageSquareText size={16} />
                    <input
                      className="input input-code"
                      value={code}
                      onChange={(event) =>
                        setCode(event.target.value.replace(/[^\dA-Za-z]/g, "").slice(0, 8))
                      }
                      placeholder="输入 5 位验证码"
                      inputMode="numeric"
                      autoComplete="one-time-code"
                      autoFocus
                    />
                  </div>
                  <span className="field-hint">
                    验证码会发送到你的 Telegram 客户端（不是短信），在「Telegram 服务通知」中查看。
                  </span>
                </label>
                <button type="submit" className="btn btn-primary btn-block" disabled={busy}>
                  {busy ? <Loader2 size={17} className="spin" /> : <CheckCircle2 size={17} />}
                  {busy ? "正在验证…" : "验证并登录"}
                </button>
                <div className="auth-links-row">
                  <button type="button" className="text-btn" onClick={goPhone} disabled={busy}>
                    <ArrowLeft size={14} />
                    更换手机号
                  </button>
                  <button
                    type="button"
                    className="text-btn"
                    onClick={() => void resendCode()}
                    disabled={busy}
                  >
                    <RefreshCw size={13} />
                    重新发送验证码
                  </button>
                </div>
              </form>
            )}

            {step === "password" && (
              <form className="auth-form" onSubmit={verifyPassword}>
                <label className="field">
                  <span className="field-label">两步验证密码</span>
                  <div className="input-with-icon">
                    <LockKeyhole size={16} />
                    <input
                      className="input"
                      type={showPassword ? "text" : "password"}
                      value={password}
                      onChange={(event) => setPassword(event.target.value)}
                      placeholder="输入两步验证密码"
                      autoComplete="current-password"
                      autoFocus
                    />
                    <button
                      type="button"
                      className="input-action"
                      onClick={() => setShowPassword((value) => !value)}
                      aria-label={showPassword ? "隐藏密码" : "显示密码"}
                      tabIndex={-1}
                    >
                      {showPassword ? <EyeOff size={16} /> : <Eye size={16} />}
                    </button>
                  </div>
                </label>
                <button type="submit" className="btn btn-primary btn-block" disabled={busy}>
                  {busy ? <Loader2 size={17} className="spin" /> : <ShieldCheck size={17} />}
                  {busy ? "正在验证…" : "完成登录"}
                </button>
                <div className="auth-links-row">
                  <button type="button" className="text-btn" onClick={goPhone} disabled={busy}>
                    <ArrowLeft size={14} />
                    更换手机号 / 重新登录
                  </button>
                </div>
              </form>
            )}

            <div className="auth-card-foot">
              所有配置保存在本机 <code>config.yaml</code> · 登录状态保存在 <code>tgmsg.session</code>
            </div>
          </div>
        </section>
      </div>
    </div>
  );
}
