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
export type ChatResponseMode = 'rag_context' | 'llm_content';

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
  attachments?: LocalAttachment[];  // non-empty only for locally-composed user messages
  isStreaming?: boolean;
  expectsComparisonTable?: boolean;
}

export interface ChatRequest {
  message: string;
  history: Array<Pick<ChatMessage, 'role' | 'content'>>;
}

export type AttachmentType = 'image' | 'video' | 'pdf' | 'table' | 'code' | 'formula' | 'document';

export interface Attachment {
  id: string;
  message_id: string;
  filename: string;
  mime_type: string;
  attachment_type: AttachmentType;
  url: string;
  created_at: string;
}

/**
 * A file selected locally before (or after) upload.
 * `uploadedId` is set once the backend has stored the file.
 */
export interface LocalAttachment {
  localId: string;           // client-side temp ID
  file: File;
  attachmentType: AttachmentType;
  previewUrl: string;        // object URL for image/video previews
  uploadedId?: string;       // backend attachment ID, set after successful upload
  uploading?: boolean;
  error?: string;
}

// ---------------------------------------------------------------------------
// API error shape
// ---------------------------------------------------------------------------

export interface ApiError {
  error: string;
  message: string;
}

// ---------------------------------------------------------------------------
// DB Search
// ---------------------------------------------------------------------------

export type DbSearchQueryType = 'table' | 'count';

export type DbSearchRow = Record<string, unknown>;

export interface DbSearchResponse {
  success: boolean;
  queryType: DbSearchQueryType;
  generatedSql: string;
  data: DbSearchRow[] | { count: number };
}

// ---------------------------------------------------------------------------
// CSV / Google Sheets Query Agent
// ---------------------------------------------------------------------------

export type SheetQuerySourceType = 'upload' | 'google_sheet';

export interface SheetQueryResponse {
  success: boolean;
  sourceType: SheetQuerySourceType;
  sourceName: string;
  worksheetName: string | null;
  rowCount: number;
  columnCount: number;
  columns: string[];
  answer: string;
  previewRows: Array<Record<string, unknown>>;
  intermediateSteps: string[];
}

// ---------------------------------------------------------------------------
// Research Digest Agent
// ---------------------------------------------------------------------------

export interface ResearchDigestInput {
  topic: string;
  objective?: string;
  max_papers?: number;
  max_batches?: number;
}

export interface ResearchDigestPaper {
  arxiv_id: string;
  title: string;
  summary: string;
  authors: string[];
  categories: string[];
  published: string;
  updated: string;
  url: string;
  relevance_score: number;
}

export interface ResearchEvidenceSummary {
  papers_collected: number;
  unique_categories: number;
  unique_years: number;
  average_relevance: number;
  top_relevance: number;
  sufficient: boolean;
  reason: string;
}

export interface ResearchDigestSection {
  section: string;
  content: string;
}

export type ResearchDigestEventType =
  | 'progress'
  | 'evidence'
  | 'papers'
  | 'section_start'
  | 'section_chunk'
  | 'section_end'
  | 'complete'
  | 'error'
  | 'done';

export interface ResearchDigestStreamEvent {
  type: ResearchDigestEventType;
  payload?: unknown;
}

// ---------------------------------------------------------------------------
// Tic Tac Toe Game
// ---------------------------------------------------------------------------

export type TicTacToeGameStatus = 'active' | 'human_won' | 'ai_won' | 'draw' | 'human_quit';

export interface TicTacToeState {
  game_id: string;
  user_id: string;
  board: string[];  // List of 9 cells: "", "X", or "O"
  current_player: 'human' | 'ai';
  game_status: TicTacToeGameStatus;
  last_ai_move: number | null;
  ai_reasoning: string | null;
  human_move_count: number;
  ai_move_count: number;
  created_at: string;
  updated_at: string;
}

export interface TicTacToeMoveResponse {
  game: TicTacToeState;
  human_move_accepted: boolean;
  ai_move_position: number | null;
  ai_reasoning: string | null;
  message: string;
}

// ---------------------------------------------------------------------------
// AI Ticket Automation
// ---------------------------------------------------------------------------

export type TicketPriority = 'Low' | 'Medium' | 'High';
export type TicketStatus = 'Open' | 'In Progress' | 'Resolved' | 'Closed';

export interface TicketTableRecord {
  ticket_id: number;
  user_email: string;
  issue: string;
  category: 'Authentication' | 'Payment' | 'Technical' | 'General Inquiry' | 'Other';
  priority: TicketPriority;
  summary: string;
  response: string;
  status: TicketStatus;
  assigned_team: string | null;
  created_at: string;
}

export interface TicketListResponse {
  total: number;
  tickets: TicketTableRecord[];
}

export interface TicketCreateResponse {
  success: boolean;
  message: string;
  ticket_id?: number | null;
}
