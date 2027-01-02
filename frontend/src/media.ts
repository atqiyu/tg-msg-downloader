import { getAndroidBridge } from "./android";
import { previewUrl } from "./format";
import type { Artifact } from "./types";

export function isPreviewableMime(mime: string): boolean {
  const normalized = (mime || "").split(";", 1)[0].trim().toLowerCase();
  return normalized.startsWith("image/") || normalized.startsWith("video/") || normalized.startsWith("audio/");
}

/**
 * Returns a loopback URL for a media file previously exported to Android
 * MediaStore (served by the native preview proxy). Returns null elsewhere.
 */
export function exportedMediaUrl(artifact: Artifact): string | null {
  if (!artifact.exported || !artifact.exported_to) return null;
  const bridge = getAndroidBridge();
  if (!bridge?.mediaUrl) return null;
  try {
    const url = bridge.mediaUrl(artifact.exported_to);
    if (!url) return null;
    // Only trust the app's own loopback proxy.
    return /^http:\/\/(127\.0\.0\.1|localhost):\d+\//.test(url) ? url : null;
  } catch {
    return null;
  }
}

/** Resolves a usable inline preview source for a media artifact. */
export function artifactPreviewSrc(artifact: Artifact): string | null {
  if (!isPreviewableMime(artifact.mime)) return null;
  if (artifact.exported) return exportedMediaUrl(artifact);
  if (artifact.previewable) return previewUrl(artifact.url);
  return null;
}

export function canOpenExternally(artifact: Artifact): boolean {
  if (!artifact.exported || !artifact.exported_to) return false;
  return Boolean(getAndroidBridge()?.openMedia);
}

export function openExportedMedia(artifact: Artifact): boolean {
  if (!artifact.exported || !artifact.exported_to) return false;
  const bridge = getAndroidBridge();
  if (!bridge?.openMedia) return false;
  try {
    return bridge.openMedia(artifact.exported_to);
  } catch {
    return false;
  }
}
