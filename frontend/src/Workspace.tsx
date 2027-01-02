import {
  BrowserRouter,
  Navigate,
  Route,
  Routes,
  useLocation,
} from "react-router-dom";
import { MobileTabBar, MobileTopBar } from "./components/MobileChrome";
import { Sidebar } from "./components/Sidebar";
import { TaskDetailModal } from "./components/TaskDetailModal";
import { Toasts } from "./components/Toasts";
import { ChatMessagesPage } from "./pages/ChatMessagesPage";
import { ChatsPage } from "./pages/ChatsPage";
import { DownloadPage } from "./pages/DownloadPage";
import { HistoryPage } from "./pages/HistoryPage";
import { SettingsPage } from "./pages/SettingsPage";

function WorkspaceRoutes() {
  const location = useLocation();
  const inChat = /^\/chats\/[^/]+\/?$/.test(location.pathname);

  return (
    <div className={`app-shell ${inChat ? "is-chat-route" : ""}`}>
      <Sidebar />
      {!inChat && <MobileTopBar />}
      <main className="main">
        <Routes>
          <Route path="/" element={<DownloadPage />} />
          <Route path="/chats" element={<ChatsPage />} />
          <Route path="/chats/:chatId" element={<ChatMessagesPage />} />
          <Route path="/history" element={<HistoryPage />} />
          <Route path="/settings" element={<SettingsPage />} />
          <Route path="*" element={<Navigate to="/" replace />} />
        </Routes>
      </main>
      {!inChat && <MobileTabBar />}
      <TaskDetailModal />
      <Toasts />
    </div>
  );
}

export function Workspace() {
  return (
    <BrowserRouter>
      <WorkspaceRoutes />
    </BrowserRouter>
  );
}
