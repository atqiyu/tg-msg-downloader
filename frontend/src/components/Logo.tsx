import { useId } from "react";

export function LogoMark({ size = 36 }: { size?: number }) {
  const id = useId().replace(/:/g, "");
  return (
    <svg
      width={size}
      height={size}
      viewBox="0 0 64 64"
      fill="none"
      xmlns="http://www.w3.org/2000/svg"
      aria-hidden="true"
      className="logo-mark"
    >
      <defs>
        <linearGradient id={`lg-${id}`} x1="6" y1="4" x2="58" y2="60" gradientUnits="userSpaceOnUse">
          <stop stopColor="#4f8cff" />
          <stop offset="0.55" stopColor="#3b6ef6" />
          <stop offset="1" stopColor="#22d3ee" />
        </linearGradient>
      </defs>
      <rect width="64" height="64" rx="17" fill={`url(#lg-${id})`} />
      <path
        d="M49.5 15.5 12.8 29.7c-1.6.6-1.5 2.8.1 3.3l9.3 2.9 3.2 10.2c.5 1.5 2.4 1.8 3.3.6l5-6.3 8.7 6.4c1.3 1 3.2.3 3.6-1.3l6.6-28.6c.4-1.7-1.3-3-3.1-2.4Z"
        fill="#fff"
        fillOpacity=".96"
      />
      <path
        d="m22.2 35.9 21.4-14.2-15.2 16.1-.6 6.1-3.2-8.2-.1.2Z"
        fill="#bfdbfe"
      />
      <path
        d="M28.4 37.8 43 23.2c.5-.4 1.2.2.8.7L31 38.5l-.5 5.6-2.5-6.1.4-.2Z"
        fill="#3b6ef6"
        fillOpacity=".55"
      />
    </svg>
  );
}

export function Brand({ compact = false }: { compact?: boolean }) {
  return (
    <div className={`brand ${compact ? "brand-compact" : ""}`}>
      <LogoMark size={38} />
      {!compact && (
        <div className="brand-text">
          <div className="brand-name">TG Message</div>
          <div className="brand-sub">Telegram 消息下载器</div>
        </div>
      )}
    </div>
  );
}
