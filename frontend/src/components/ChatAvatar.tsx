import { avatarUrl, gradientFor, initialsFor } from "../format";

interface ChatAvatarProps {
  chatId: string | number;
  title: string;
  hasPhoto?: boolean;
  photoId?: string | null;
  size?: "sm" | "md" | "lg";
  loading?: "lazy" | "eager";
}

export function ChatAvatar({
  chatId,
  title,
  hasPhoto = false,
  photoId = null,
  size = "md",
  loading = "lazy",
}: ChatAvatarProps) {
  const src = hasPhoto ? avatarUrl(chatId, photoId) : "";
  return (
    <div
      className={`avatar avatar-${size}`}
      style={{ background: gradientFor(chatId) }}
      aria-hidden="true"
    >
      <span className="avatar-initials">{initialsFor(title)}</span>
      {src && (
        <img
          key={src}
          className="avatar-img"
          src={src}
          alt=""
          loading={loading}
          decoding="async"
          draggable={false}
          onError={(event) => {
            event.currentTarget.style.display = "none";
          }}
        />
      )}
    </div>
  );
}
