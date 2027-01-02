import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useState,
  type ReactNode,
} from "react";
import { getAndroidBridge } from "./android";

export type Theme = "dark" | "light";

const STORAGE_KEY = "tgmsg-theme";

function isTheme(value: unknown): value is Theme {
  return value === "dark" || value === "light";
}

/**
 * Resolve the initial theme. Inside the Android app localStorage is scoped to
 * the random localhost port of each launch, so the native preference wins.
 */
export function detectTheme(): Theme {
  const native = getAndroidBridge()?.getTheme?.();
  if (isTheme(native)) return native;
  try {
    const stored = window.localStorage.getItem(STORAGE_KEY);
    if (isTheme(stored)) return stored;
  } catch {
    // Storage may be unavailable in privacy mode.
  }
  return "dark";
}

export function applyTheme(theme: Theme, syncNative = true): void {
  const root = document.documentElement;
  root.dataset.theme = theme;
  root.style.colorScheme = theme;
  const meta = document.querySelector<HTMLMetaElement>('meta[name="theme-color"]');
  if (meta) {
    meta.content = theme === "light" ? "#f3f6fb" : "#070b14";
  }
  if (syncNative) {
    try {
      getAndroidBridge()?.setTheme?.(theme);
    } catch {
      // Older shells without the bridge method simply use the WebView UI.
    }
  }
}

/** Applies the stored theme before the first React render to avoid a flash. */
export function initTheme(): Theme {
  const theme = detectTheme();
  applyTheme(theme);
  return theme;
}

interface ThemeContextValue {
  theme: Theme;
  setTheme: (theme: Theme) => void;
  toggleTheme: () => void;
}

const ThemeContext = createContext<ThemeContextValue | null>(null);

export function ThemeProvider({ children }: { children: ReactNode }) {
  const [theme, setThemeState] = useState<Theme>(() => detectTheme());

  const setTheme = useCallback((next: Theme) => {
    setThemeState(next);
    applyTheme(next);
    try {
      window.localStorage.setItem(STORAGE_KEY, next);
    } catch {
      // ignore storage failures
    }
  }, []);

  const toggleTheme = useCallback(() => {
    setTheme(theme === "dark" ? "light" : "dark");
  }, [setTheme, theme]);

  useEffect(() => {
    // Sync native system bars / WebView background on first mount as well.
    applyTheme(theme);
  }, [theme]);

  const value = useMemo<ThemeContextValue>(
    () => ({ theme, setTheme, toggleTheme }),
    [theme, setTheme, toggleTheme],
  );

  return <ThemeContext.Provider value={value}>{children}</ThemeContext.Provider>;
}

export function useTheme(): ThemeContextValue {
  const value = useContext(ThemeContext);
  if (!value) {
    throw new Error("useTheme 必须在 ThemeProvider 内使用");
  }
  return value;
}
