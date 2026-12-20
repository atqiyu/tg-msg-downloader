import { useCallback, useEffect, useState } from "react";
import { api } from "./api";
import { AppProvider } from "./AppContext";
import { AuthScreen } from "./components/AuthScreen";
import { BootScreen } from "./components/BootScreen";
import type { AppStatus } from "./types";
import { Workspace } from "./Workspace";

export default function App() {
  const [status, setStatus] = useState<AppStatus | null>(null);
  const [bootError, setBootError] = useState<string | null>(null);

  const refreshStatus = useCallback(async (): Promise<AppStatus> => {
    const next = await api.status();
    setStatus(next);
    setBootError(null);
    return next;
  }, []);

  const boot = useCallback(async () => {
    setBootError(null);
    try {
      await refreshStatus();
    } catch (err) {
      setBootError(err instanceof Error ? err.message : "无法连接本地服务");
    }
  }, [refreshStatus]);

  useEffect(() => {
    void boot();
  }, [boot]);

  if (!status) {
    return <BootScreen error={bootError} onRetry={() => void boot()} />;
  }

  if (!status.authorized) {
    return <AuthScreen status={status} refreshStatus={refreshStatus} />;
  }

  return (
    <AppProvider status={status} refreshStatus={refreshStatus}>
      <Workspace />
    </AppProvider>
  );
}
