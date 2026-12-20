import { useState } from "react";
import { Film, Image as ImageIcon, PlayCircle } from "lucide-react";
import type { MessageItem } from "../types";
import { thumbnailUrl } from "../format";

const VIDEO_KINDS = new Set(["video", "video_note", "gif"]);

interface MessageThumbnailProps {
  chatId: string | number;
  message: MessageItem;
  onClick?: () => void;
  dataMessageId?: number;
}

export function MessageThumbnail({
  chatId,
  message,
  onClick,
  dataMessageId,
}: MessageThumbnailProps) {
  const [failedSrc, setFailedSrc] = useState<string | null>(null);
  if (!message.has_thumbnail) return null;

  const src = thumbnailUrl(chatId, message.id, message.thumbnail_version);
  const isVideo = VIDEO_KINDS.has(message.media_type);
  const failed = failedSrc === src;

  const content = failed ? (
    <div className="message-thumb-fallback">
      {isVideo ? <Film size={22} /> : <ImageIcon size={22} />}
      <span>{message.media_label}</span>
    </div>
  ) : (
    <>
      <img
        src={src}
        alt={`${message.media_label}缩略图`}
        loading="lazy"
        decoding="async"
        draggable={false}
        onError={() => setFailedSrc(src)}
      />
      {isVideo && (
        <span className="message-thumb-play" aria-hidden="true">
          <PlayCircle size={24} />
        </span>
      )}
    </>
  );

  const className = `message-thumb ${failed ? "is-fallback" : ""}`;
  if (onClick) {
    return (
      <button
        type="button"
        className={`${className} message-thumb-btn`}
        data-message-id={dataMessageId}
        onClick={onClick}
        title="打开下载选项"
        aria-label={`下载消息 ${message.id} 的${message.media_label}`}
      >
        {content}
      </button>
    );
  }
  return (
    <div className={className} data-message-id={dataMessageId}>
      {content}
    </div>
  );
}
