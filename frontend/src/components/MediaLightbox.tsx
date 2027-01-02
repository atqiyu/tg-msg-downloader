import { useEffect } from "react";
import { createPortal } from "react-dom";
import { X } from "lucide-react";

export interface LightboxState {
  src: string;
  mime: string;
  name: string;
}

export function MediaLightbox({
  state,
  onClose,
}: {
  state: LightboxState | null;
  onClose: () => void;
}) {
  useEffect(() => {
    if (!state) return;
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === "Escape") onClose();
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [state, onClose]);

  if (!state) return null;
  const isVideo = state.mime.startsWith("video/");
  const isAudio = state.mime.startsWith("audio/");

  return createPortal(
    <div
      className="media-lightbox"
      role="dialog"
      aria-modal="true"
      aria-label={state.name}
      onClick={(event) => {
        if (event.target === event.currentTarget) onClose();
      }}
    >
      <div className="media-lightbox-panel">
        <div className="media-lightbox-head">
          <span className="media-lightbox-name" title={state.name}>
            {state.name}
          </span>
          <button
            type="button"
            className="media-lightbox-close"
            onClick={onClose}
            aria-label="关闭预览"
          >
            <X size={20} />
          </button>
        </div>
        <div className="media-lightbox-body">
          {isVideo ? (
            <video controls autoPlay playsInline src={state.src} />
          ) : isAudio ? (
            <audio controls autoPlay src={state.src} />
          ) : (
            <img src={state.src} alt={state.name} />
          )}
        </div>
      </div>
    </div>,
    document.body,
  );
}
