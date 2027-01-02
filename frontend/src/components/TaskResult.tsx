import { useState, type ReactNode } from "react";
import {
  CheckCircle2,
  Download,
  ExternalLink,
  File,
  FileAudio,
  FileImage,
  FileJson,
  FileText,
  FileVideo,
  Film,
  HardDrive,
  Info,
  Link2,
  MessageSquareText,
  User,
} from "lucide-react";
import type { Artifact, MediaInfo, Task } from "../types";
import {
  fileKindLabel,
  formatBytes,
  formatDateTime,
  formatDuration,
} from "../format";
import {
  artifactPreviewSrc,
  canOpenExternally,
  openExportedMedia,
} from "../media";
import { MediaLightbox, type LightboxState } from "./MediaLightbox";

export function ArtifactIcon({ artifact, size = 18 }: { artifact: Artifact; size?: number }) {
  const name = artifact.name.toLowerCase();
  if (name.endsWith(".json")) return <FileJson size={size} />;
  if (name.endsWith(".txt")) return <FileText size={size} />;
  const mime = artifact.mime || "";
  if (mime.startsWith("image/")) return <FileImage size={size} />;
  if (mime.startsWith("video/")) return <FileVideo size={size} />;
  if (mime.startsWith("audio/")) return <FileAudio size={size} />;
  return <File size={size} />;
}

export function MediaPreview({ artifacts }: { artifacts: Artifact[] }) {
  const [viewer, setViewer] = useState<LightboxState | null>(null);
  const previewable = artifacts
    .map((artifact) => ({ artifact, src: artifactPreviewSrc(artifact) }))
    .filter((item): item is { artifact: Artifact; src: string } => Boolean(item.src));
  if (!previewable.length) return null;

  const images = previewable.filter(({ artifact }) => artifact.mime.startsWith("image/"));
  const videos = previewable.filter(({ artifact }) => artifact.mime.startsWith("video/"));
  const audios = previewable.filter(({ artifact }) => artifact.mime.startsWith("audio/"));

  return (
    <div className="media-preview">
      {images.length > 0 && (
        <div className={`media-image-grid ${images.length === 1 ? "single" : ""}`}>
          {images.slice(0, 6).map(({ artifact, src }) => (
            <button
              type="button"
              key={artifact.path}
              className="media-thumb media-thumb-btn"
              onClick={() =>
                setViewer({ src, mime: artifact.mime, name: artifact.name })
              }
              title={`预览 ${artifact.name}`}
            >
              <img src={src} alt={artifact.name} loading="lazy" />
              <span className="media-thumb-name">{artifact.name}</span>
            </button>
          ))}
          {images.length > 6 && (
            <div className="media-more">+{images.length - 6}</div>
          )}
        </div>
      )}
      {videos.map(({ artifact, src }) => (
        <div className="media-video-wrap" key={artifact.path}>
          <video
            className="video-player"
            controls
            playsInline
            preload="metadata"
            src={src}
          />
          <div className="media-caption">
            <Film size={14} />
            <span className="media-caption-name">{artifact.name}</span>
            <button
              type="button"
              className="text-btn media-expand-btn"
              onClick={() =>
                setViewer({ src, mime: artifact.mime, name: artifact.name })
              }
            >
              全屏预览
            </button>
          </div>
        </div>
      ))}
      {audios.map(({ artifact, src }) => (
        <div className="media-audio-wrap" key={artifact.path}>
          <div className="media-caption">
            <FileAudio size={14} />
            {artifact.name}
          </div>
          <audio controls preload="metadata" src={src} />
        </div>
      ))}
      <MediaLightbox state={viewer} onClose={() => setViewer(null)} />
    </div>
  );
}

function MetaItem({
  icon,
  label,
  children,
}: {
  icon: ReactNode;
  label: string;
  children: ReactNode;
}) {
  return (
    <div className="meta-item">
      <div className="meta-label">
        {icon}
        {label}
      </div>
      <div className="meta-value">{children}</div>
    </div>
  );
}

function mediaDetails(media: MediaInfo | null) {
  if (!media) return [];
  const rows: Array<{ label: string; value: ReactNode }> = [];
  if (media.type) rows.push({ label: "媒体类型", value: media.type });
  if (media.file_name) rows.push({ label: "文件名", value: media.file_name });
  if (media.width && media.height) {
    rows.push({ label: "尺寸", value: `${media.width} × ${media.height}` });
  }
  if (media.resolution) rows.push({ label: "画质", value: media.resolution });
  if (media.codec) rows.push({ label: "视频编码", value: media.codec.toUpperCase() });
  if (media.duration) rows.push({ label: "时长", value: formatDuration(media.duration) });
  if (media.size) rows.push({ label: "大小", value: formatBytes(media.size) });
  if (media.mime_type) rows.push({ label: "MIME", value: media.mime_type });
  if (media.webpage?.url) {
    rows.push({
      label: "网页链接",
      value: (
        <a className="link" href={media.webpage.url} target="_blank" rel="noreferrer">
          {media.webpage.title || media.webpage.url}
        </a>
      ),
    });
  }
  return rows;
}

export function TaskResultView({
  task,
  variant,
}: {
  task: Task;
  variant: "card" | "detail";
}) {
  const result = task.result;
  if (!result) return null;
  const meta = result.metadata;
  const mediaArtifacts = result.artifacts.filter((artifact) => artifact.kind === "media");
  const metadataArtifacts = result.artifacts.filter((artifact) => artifact.kind !== "media");
  const detailRows = mediaDetails(meta.media);
  const versions = meta.media?.available_versions ?? [];
  const detailed = variant === "detail";

  return (
    <div className={`task-result task-result-${variant}`}>
      {mediaArtifacts.length > 0 && <MediaPreview artifacts={mediaArtifacts} />}

      {meta.text && (
        <div className={`result-text ${detailed ? "" : "clamp-3"}`}>
          {meta.text}
        </div>
      )}

      {detailed && (
        <>
          <div className="detail-section">
            <div className="detail-section-title">
              <Info size={15} />
              消息信息
            </div>
            <div className="meta-grid">
              <MetaItem icon={<MessageSquareText size={14} />} label="聊天">
                {meta.chat_title || result.chat_title}
                {meta.chat_username ? ` (@${meta.chat_username})` : ""}
              </MetaItem>
              <MetaItem icon={<MessageSquareText size={14} />} label="消息 ID">
                {result.message_ids.join(", ")}
              </MetaItem>
              <MetaItem icon={<User size={14} />} label="发送者">
                {meta.sender?.name || meta.post_author || "—"}
              </MetaItem>
              <MetaItem icon={<Info size={14} />} label="发布时间">
                {formatDateTime(meta.date)}
              </MetaItem>
              <MetaItem icon={<Info size={14} />} label="浏览 / 转发 / 评论">
                {meta.views ?? "—"} / {meta.forwards ?? "—"} / {meta.replies_count ?? result.comments_count ?? 0}
              </MetaItem>
              <MetaItem icon={<Info size={14} />} label="相册分组">
                {meta.grouped_id ?? "—"}
              </MetaItem>
              <MetaItem icon={<Link2 size={14} />} label="消息链接">
                {meta.link ? (
                  <a className="link" href={meta.link} target="_blank" rel="noreferrer">
                    {meta.link}
                    <ExternalLink size={12} />
                  </a>
                ) : (
                  "—"
                )}
              </MetaItem>
              <MetaItem icon={<HardDrive size={14} />} label="保存目录">
                <code className="inline-code">{result.output_dir}</code>
              </MetaItem>
            </div>
          </div>

          {detailRows.length > 0 && (
            <div className="detail-section">
              <div className="detail-section-title">
                <Film size={15} />
                媒体信息
              </div>
              <div className="meta-grid">
                {detailRows.map((row) => (
                  <div className="meta-item" key={row.label}>
                    <div className="meta-label">{row.label}</div>
                    <div className="meta-value">{row.value}</div>
                  </div>
                ))}
              </div>
              {versions.length > 1 && (
                <div className="version-list">
                  <span className="version-list-label">Telegram 提供的视频版本：</span>
                  {versions.map((version, index) => (
                    <span
                      className={`version-chip ${version.resolution === meta.media?.resolution ? "active" : ""}`}
                      key={`${version.resolution}-${version.codec}-${index}`}
                    >
                      {version.is_main ? "原始" : version.resolution || "未知"}
                      {version.codec ? ` · ${version.codec.toUpperCase()}` : ""}
                      {version.size ? ` · ${formatBytes(version.size)}` : ""}
                    </span>
                  ))}
                </div>
              )}
            </div>
          )}
        </>
      )}

      {mediaArtifacts.length > 0 && (
        <div className="artifact-list">
          {mediaArtifacts.map((artifact) => (
            <div className="artifact-row" key={artifact.path}>
              <div className="artifact-icon">
                <ArtifactIcon artifact={artifact} />
              </div>
              <div className="artifact-info">
                <div className="artifact-name" title={artifact.path}>
                  {artifact.name}
                </div>
                <div className="artifact-meta">
                  {fileKindLabel(artifact.name)}
                  {artifact.mime ? ` · ${artifact.mime}` : ""} · {formatBytes(artifact.size)}
                </div>
                {artifact.exported && (
                  <div className="artifact-exported" title={artifact.exported_to || "已导出到系统媒体库"}>
                    <CheckCircle2 size={12} />
                    {artifact.exported_to ? `已导出：${artifact.exported_to}` : "已导出到系统媒体库"}
                  </div>
                )}
              </div>
              {artifact.exported ? (
                <div className="artifact-actions">
                  <span className="artifact-exported-badge">
                    <CheckCircle2 size={14} />
                    已导出
                  </span>
                  {canOpenExternally(artifact) && (
                    <button
                      type="button"
                      className="btn btn-sm btn-secondary"
                      onClick={() => openExportedMedia(artifact)}
                      title="用系统应用打开已导出文件"
                    >
                      <ExternalLink size={14} />
                      打开
                    </button>
                  )}
                </div>
              ) : (
                <a
                  className="btn btn-sm btn-secondary"
                  href={artifact.url}
                  download={artifact.name}
                >
                  <Download size={14} />
                  下载
                </a>
              )}
            </div>
          ))}
        </div>
      )}

      {metadataArtifacts.length > 0 && (
        <div className="artifact-meta-row">
          {metadataArtifacts.map((artifact) => (
            <a
              key={artifact.path}
              className="file-chip"
              href={artifact.url}
              download={artifact.name}
              title={`下载 ${artifact.name}（${formatBytes(artifact.size)}）`}
            >
              <ArtifactIcon artifact={artifact} size={14} />
              {artifact.name}
              <Download size={12} className="file-chip-dl" />
            </a>
          ))}
        </div>
      )}

      {detailed && (
        <details className="json-details">
          <summary>
            <FileJson size={15} />
            查看原始元数据 message.json
          </summary>
          <pre>{JSON.stringify(meta, null, 2)}</pre>
        </details>
      )}
    </div>
  );
}
