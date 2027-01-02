export interface UserInfo {
  id: number | null;
  name: string;
  username: string | null;
}

export interface PublicConfig {
  api_id: number;
  api_hash_set: boolean;
  api_hash_masked: string;
  session: string;
  session_path: string;
  output_dir: string;
  output_dir_resolved: string;
  comments_limit: number;
  proxy_masked: string;
  proxy_set: boolean;
  proxy_has_auth: boolean;
  proxy_enabled: boolean;
  connections: number;
  data_dir: string;
  config_path: string;
  config_file_exists: boolean;
}

export interface AppStatus {
  configured: boolean;
  config_error: string | null;
  authorized: boolean;
  password_required: boolean;
  pending_phone: string | null;
  user: UserInfo | null;
  connection_error: string | null;
  config: PublicConfig;
  version: string;
  active_tasks: number;
}

export interface ConfigUpdate {
  api_id?: number;
  api_hash?: string;
  proxy?: string;
  output_dir?: string;
  session?: string;
  connections?: number;
  comments_limit?: number;
}

export interface ChatItem {
  id: number;
  raw_id: number;
  title: string;
  chat_type: string;
  chat_type_label: string;
  username: string | null;
  archived: boolean;
  unread: number;
  date: string | null;
  has_photo: boolean;
  photo_id: string | null;
}

export interface ChatListResponse {
  items: ChatItem[];
  page: number;
  pages: number;
  total: number;
  page_size: number;
  all_total: number;
  keyword_total: number;
  archived_count: number;
  type_counts: Record<string, number>;
  keyword: string;
  chat_type: string | null;
  include_archived: boolean;
}

export interface ChatInfo {
  id: number;
  title: string;
  chat_type: string;
  chat_type_label: string;
  username: string | null;
  has_photo?: boolean;
  photo_id?: string | null;
}

export interface MessageItem {
  id: number;
  date: string | null;
  media_type: string;
  media_label: string;
  has_media: boolean;
  has_thumbnail: boolean;
  thumbnail_version: string | null;
  text: string;
  sender: string;
  grouped_id: string | null;
  views: number | null;
  forwards: number | null;
  reply_to_msg_id: number | null;
  comments_enabled: boolean;
  link: string | null;
}

export interface MessagesResponse {
  chat: ChatInfo;
  items: MessageItem[];
  has_more: boolean;
  next_offset_id: number | null;
  offset_id: number;
  limit: number;
}

export interface MessagesAroundResponse {
  chat: ChatInfo;
  items: MessageItem[];
  anchor_id: number | null;
  anchor_found: boolean;
  anchor_source: string;
  requested_message_id: number | null;
  requested_date: string | null;
  has_newer: boolean;
  has_older: boolean;
  newest_id: number | null;
  oldest_id: number | null;
  limit: number;
}

export interface MessagesNewerResponse {
  chat: ChatInfo;
  items: MessageItem[];
  has_newer: boolean;
  newest_id: number;
  after_id: number;
  limit: number;
}

export interface ResolveLinkResponse {
  chat: ChatInfo;
  message_id: number;
  topic_id: number | null;
}

export type TaskStatus = "queued" | "running" | "completed" | "failed" | "cancelled";

export interface DownloadRequest {
  target?: string;
  chat?: string;
  message_id?: number;
  album?: boolean;
  comments?: boolean;
  comments_limit?: number;
  no_media?: boolean;
  quality?: string | null;
}

export interface TaskRequest {
  target: string;
  chat: string;
  message_id: number;
  album: boolean;
  comments: boolean;
  comments_limit: number | null;
  no_media: boolean;
  quality: string | null;
  output_dir: string;
}

export interface TaskProgress {
  stage: string;
  file_name: string | null;
  message_id: number | null;
  current: number;
  total: number | null;
  percent: number | null;
  speed: number | null;
  eta: number | null;
}

export interface TaskLog {
  time: string;
  level: string;
  message: string;
}

export interface Artifact {
  path: string;
  name: string;
  size: number;
  mime: string;
  kind: "media" | "metadata" | string;
  previewable: boolean;
  exported?: boolean;
  exported_to?: string;
  url: string;
}

export interface MediaInfo {
  type?: string;
  file_name?: string;
  size?: number | null;
  mime_type?: string | null;
  width?: number | null;
  height?: number | null;
  duration?: number | null;
  resolution?: string | null;
  codec?: string | null;
  is_original?: boolean;
  available_versions?: Array<{
    resolution?: string | null;
    codec?: string | null;
    width?: number | null;
    height?: number | null;
    size?: number | null;
    is_main?: boolean;
    file_name?: string;
  }>;
  webpage?: { title?: string; url?: string; site_name?: string } | null;
}

export interface MessageMetadata {
  id: number;
  chat_id: number | null;
  chat_marked_id: number | null;
  chat_title: string;
  chat_username: string | null;
  chat_type: string;
  link: string | null;
  date: string | null;
  edit_date: string | null;
  sender: { id?: number | null; name?: string | null; username?: string | null } | null;
  text: string;
  text_markdown?: string;
  is_reply?: boolean;
  reply_to_msg_id?: number | null;
  forward?: Record<string, unknown> | null;
  media: MediaInfo | null;
  grouped_id?: number | null;
  views?: number | null;
  forwards?: number | null;
  replies_count?: number | null;
  comments_enabled?: boolean;
  discussion_channel_id?: number | null;
  post_author?: string | null;
  downloaded_files?: string[];
  downloaded_at?: string | null;
}

export interface TaskResult {
  chat_title: string;
  chat_id: number | null;
  message_id: number;
  message_ids: number[];
  output_dir: string;
  files: string[];
  comments_count: number;
  metadata: MessageMetadata;
  artifacts: Artifact[];
}

export interface Task {
  id: string;
  status: TaskStatus;
  created_at: string;
  started_at: string | null;
  finished_at: string | null;
  cancel_requested: boolean;
  request: TaskRequest;
  progress: TaskProgress;
  logs: TaskLog[];
  result: TaskResult | null;
  error: string | null;
}

export interface AuthResult {
  authorized: boolean;
  password_required?: boolean;
  user?: UserInfo | null;
  sent?: boolean;
  phone?: string;
  timeout?: number | null;
}

export interface HistoryDeleteResult {
  deleted: string[];
  missing: string[];
  skipped: Array<{ id: string; reason: string }>;
  deleted_dirs: string[];
  file_errors: string[];
  exported_locations: string[];
  delete_files: boolean;
  total: number;
}
