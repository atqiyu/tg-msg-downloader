export interface AndroidBridge {
  openMenu(): void;
  toast(message: string): void;
  shareText(text: string): void;
  openUrl(url: string): void;
  appVersion(): string;
  getTheme?(): string;
  setTheme?(theme: string): void;
  mediaUrl?(location: string): string | null;
  openMedia?(location: string): boolean;
  deleteExportedMedia?(location: string): boolean;
}

declare global {
  interface Window {
    TgmsgAndroid?: AndroidBridge;
  }
}

/** Returns the native Android bridge when the WebUI runs inside the app. */
export function getAndroidBridge(): AndroidBridge | undefined {
  if (typeof window === "undefined") return undefined;
  return window.TgmsgAndroid;
}
