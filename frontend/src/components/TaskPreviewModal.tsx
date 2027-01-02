import { useMemo, type ReactNode } from "react";
import {
  CheckCircle2,
  Clock3,
  Download,
  ExternalLink,
  FileJson,
  Film,
  Forward,
  MessageCircle,
  MessageSquareText,
  User,
} from "lucide-react";
import type { Task } from "../types";
import {
  fileKindLabel,
  formatBytes,
  formatDateTime,
} from "../format";
import {
  artifactPreviewSrc,
  canOpenExternally,
  openExportedMedia,
} from "../media";
import { Modal } from "./Modal";
import { ArtifactIcon, MediaPreview } from "./TaskResult";

function PreviewMeta({
  icon,
  label,
  children,
}: {
  icon: ReactNode;
  label: string;
  children: ReactNode;
}) {
  return (
    <div className="preview-meta-item">
      <span className="preview-meta-label">
        {icon}
        {label}
      </span>
      <span className="preview-meta-value">{children}</span>
    </div>
  );
}

/** Focused, read-only preview of a downloaded message (text + media). */
export function TaskPreviewModal({
  task,
  open,
  onClose,
}: {
  task: Task;
  open: boolean;
  onClose: () => void;
}) {
  const result = task.result;
  const meta = result?.metadata;

  const mediaArtifacts = useMemo(
    () => (result?.artifacts ?? []).filter((artifact) => artifact.kind === "media"),
    [result],
  );
  const metadataArtifacts = useMemo(
    () => (result?.artifacts ?? []).filter((artifact) => artifact.kind !== "media"),
    [result],
  );
  const hasPreviewableMedia = useMemo(
    () => mediaArtifacts.some((artifact) => Boolean(artifactPreviewSrc(artifact))),
    [mediaArtifacts],
  );

  if (!open || !result || !meta) return null;
  const messageIds = result.message_ids ?? [];

  return (
    <Modal
      open
      onClose={onClose}
      size="xl"
      title={
        <div className="preview-title">
          <MessageSquareText size={18} />
          消息内容预览
        </div>
      }
      subtitle={
        <div className="detail-subtitle-row">
          <span className="task-target">
            {result.chat_title || task.request.target}
          </span>
          <span className="task-time">
            消息 #{messageIds.length > 1 ? messageIds.join(", ") : result.message_id}
          </span>
        </div>
      }
      footer={
        <button type="button" className="btn btn-secondary" onClick={onClose}>
          关闭
        </button>
      }
    >
      <div className="preview-body">
        <div className="preview-meta-grid">
          <PreviewMeta icon={<User size={13} />} label="发送者">
            {meta.sender?.name || meta.post_author || "—"}
          </PreviewMeta>
          <PreviewMeta icon={<Clock3 size={13} />} label="发布时间">
            {formatDateTime(meta.date)}
          </PreviewMeta>
          <PreviewMeta icon={<MessageCircle size={13} />} label="浏览 / 转发 / 评论">
            {meta.views ?? "—"} / {meta.forwards ?? "—"} /{" "}
            {meta.replies_count ?? result.comments_count ?? 0}
          </PreviewMeta>
          <PreviewMeta icon={<Forward size={13} />} label="消息链接">
            {meta.link ? (
              <a
                className="link"
                href={meta.link}
                target="_blank"
                rel="noreferrer"
              >
                {meta.link}
                <ExternalLink size={12} />
              </a>
            ) : (
              "—"
            )}
          </PreviewMeta>
        </div>

        <section className="preview-section">
          <div className="preview-section-title">
            <MessageSquareText size={15} />
            消息正文
          </div>
          {meta.text ? (
            <div className="preview-message-text">{meta.text}</div>
          ) : (
            <div className="preview-empty">该消息没有文本内容</div>
          )}
        </section>

        {mediaArtifacts.length > 0 && (
          <section className="preview-section">
            <div className="preview-section-title">
              <Film size={15} />
              媒体预览
              <span className="count-badge">{mediaArtifacts.length}</span>
            </div>
            {hasPreviewableMedia ? (
              <MediaPreview artifacts={mediaArtifacts} />
            ) : (
              <div className="preview-empty">
                媒体文件当前不在本机，或该文件类型不支持预览。
              </div>
            )}
            <div className="artifact-list preview-artifacts">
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
                      {artifact.mime ? ` · ${artifact.mime}` : ""} ·{" "}
                      {formatBytes(artifact.size)}
                    </div>
                    {artifact.exported && (
                      <div
                        className="artifact-exported"
                        title={artifact.exported_to || "已导出到系统媒体库"}
                      >
                        <CheckCircle2 size={12} />
                        {artifact.exported_to
                          ? `已导出：${artifact.exported_to}`
                          : "已导出到系统媒体库"}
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
          </section>
        )}

        {metadataArtifacts.length > 0 && (
          <section className="preview-section">
            <div className="preview-section-title">
              <FileJson size={15} />
              附加文件
            </div>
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
          </section>
        )}

        <details className="json-details preview-json">
          <summary>
            <FileJson size={15} />
            查看消息元数据 JSON
          </summary>
          <pre>{JSON.stringify(meta, null, 2)}</pre>
        </details>
      </div>
    </Modal>
  );
}
