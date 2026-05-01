/**
 * Shared TypeScript interfaces for all API response shapes.
 * Import types from here — never define inline in components.
 *
 * Add types here as features are implemented.
 */

// ---------------------------------------------------------------------------
// Auth
// ---------------------------------------------------------------------------

export interface User {
  id: string;
  email: string;
  created_at: string;
}

// ---------------------------------------------------------------------------
// Threads
// ---------------------------------------------------------------------------

export interface Thread {
  id: string;
  user_id: string;
  title: string | null;
  created_at: string;
}

// ---------------------------------------------------------------------------
// Messages
// ---------------------------------------------------------------------------

export type MessageRole = 'user' | 'assistant';

export interface Message {
  id: string;
  thread_id: string;
  role: MessageRole;
  content: string;
  created_at: string;
}

export interface ChatMessage {
  id: string;
  role: MessageRole;
  content: string;
}

export interface ChatRequest {
  message: string;
  history: Array<Pick<ChatMessage, 'role' | 'content'>>;
}

// ---------------------------------------------------------------------------
// Attachments
// ---------------------------------------------------------------------------

export type AttachmentType = 'image' | 'video' | 'pdf' | 'spreadsheet' | 'text';

export interface Attachment {
  id: string;
  message_id: string;
  filename: string;
  mime_type: string;
  attachment_type: AttachmentType;
  url: string;
  created_at: string;
}

// ---------------------------------------------------------------------------
// API error shape
// ---------------------------------------------------------------------------

export interface ApiError {
  error: string;
  message: string;
}
