import { AlertTriangle, RefreshCw } from "lucide-react";
import { LogoMark } from "./Logo";

interface BootScreenProps {
  error: string | null;
  onRetry: () => void;
}

export function BootScreen({ error, onRetry }: BootScreenProps) {
  return (
    <div className="auth-page">
      <div className="aurora aurora-one" />
      <div className="aurora aurora-two" />
      <div className="boot-card">
        <div className={`boot-logo ${error ? "" : "boot-logo-pulse"}`}>
          <LogoMark size={54} />
        </div>
        {error ? (
          <>
            <div className="boot-error-icon">
              <AlertTriangle size={22} />
            </div>
            <h1>无法连接本地服务</h1>
            <p>{error}</p>
            <button type="button" className="btn btn-primary" onClick={onRetry}>
              <RefreshCw size={16} />
              重试
            </button>
          </>
        ) : (
          <>
            <h1>正在启动工作台</h1>
            <p>正在检查本地服务与 Telegram 连接…</p>
            <div className="boot-bar">
              <div className="boot-bar-fill" />
            </div>
            <div className="boot-hint">
              首次连接可能需要几秒；如果配置了代理，请确认代理端口已开启。
            </div>
          </>
        )}
      </div>
    </div>
  );
}
