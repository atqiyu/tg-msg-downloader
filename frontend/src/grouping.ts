import type { MessageItem } from "./types";

export interface MessageGroup {
  key: string;
  groupedId: string | null;
  /** 保持接口返回顺序（按时间倒序，最新在前） */
  messages: MessageItem[];
}

/**
 * 把连续且 grouped_id 相同的消息合并为一组。
 * Telegram 相册（媒体组）的消息共享 grouped_id，且在历史消息中连续出现。
 */
export function groupMessages(items: MessageItem[]): MessageGroup[] {
  const groups: MessageGroup[] = [];
  for (const message of items) {
    const groupedId = message.grouped_id ?? null;
    const previous = groups[groups.length - 1];
    if (groupedId !== null && previous && previous.groupedId === groupedId) {
      previous.messages.push(message);
      continue;
    }
    groups.push({
      key:
        groupedId !== null
          ? `album:${groupedId}:${message.id}`
          : `message:${message.id}`,
      groupedId,
      messages: [message],
    });
  }
  return groups;
}

/** 相册内按发送顺序（ID 升序）展示，接口本身按时间倒序返回。 */
export function albumItems(messages: MessageItem[]): MessageItem[] {
  return [...messages].sort((left, right) => left.id - right.id);
}
