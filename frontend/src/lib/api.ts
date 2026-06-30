/**
 * Centralised API client.
 * All requests go through this file — never call fetch directly in components.
 * The Vite dev server proxies /api/* to http://localhost:8000.
 */

import type {
  ChatMessage,
  ChatRequest,
  User,
  Thread,
  Message,
  ChatResponseMode,
  DbSearchResponse,
  SheetQueryResponse,
  SheetQuerySourceType,
  ResearchDigestInput,
  ResearchDigestStreamEvent,
  TicTacToeState,
  TicTacToeMoveResponse,
} from '../types';

const BASE_URL = import.meta.env.VITE_API_BASE_URL ?? '/api';
const REQUEST_TIMEOUT_MS = 10000;

/**
 * Extract a human-readable message from a FastAPI error response body.
 * FastAPI can return { detail: "string" } or { detail: { message: "...", error: "..." } }.
 */
function extractErrorMessage(body: unknown, fallback: string): string {
  if (!body || typeof body !== 'object') return fallback;
  const b = body as Record<string, unknown>;
  // Nested dict: { detail: { message: '...' } }
  if (b.detail && typeof b.detail === 'object') {
    const d = b.detail as Record<string, unknown>;
    if (typeof d.message === 'string' && d.message) return d.message;
  }
  // Simple string: { detail: '...' }
  if (typeof b.detail === 'string' && b.detail) return b.detail;
  // Direct message field
  if (typeof b.message === 'string' && b.message) return b.message;
  return fallback;
}

type RequestOptions = Omit<RequestInit, 'body'> & {
  body?: unknown;
};

async function request<T>(path: string, options: RequestOptions = {}): Promise<T> {
  const { body, headers, ...rest } = options;

  const controller = new AbortController();
  const timeoutId = setTimeout(() => controller.abort(), REQUEST_TIMEOUT_MS);

  let response: Response;
  try {
    response = await fetch(`${BASE_URL}${path}`, {
      credentials: 'include', // send httpOnly cookie with every request
      headers: {
        ...(body !== undefined ? { 'Content-Type': 'application/json' } : {}),
        ...headers,
      },
      body: body !== undefined ? JSON.stringify(body) : undefined,
      signal: controller.signal,
      ...rest,
    });
  } catch (error) {
    if (error instanceof DOMException && error.name === 'AbortError') {
      throw new Error('Request timed out. Please check backend server and try again.');
    }
    throw error;
  } finally {
    clearTimeout(timeoutId);
  }

  if (!response.ok) {
    const body = await response.json().catch(() => null);
    throw new Error(extractErrorMessage(body, response.statusText));
  }

  // 204 No Content — return undefined cast to T
  if (response.status === 204) return undefined as T;

  return response.json() as Promise<T>;
}

export const api = {
  get: <T>(path: string, options?: RequestOptions) =>
    request<T>(path, { method: 'GET', ...options }),

  post: <T>(path: string, body?: unknown, options?: RequestOptions) =>
    request<T>(path, { method: 'POST', body, ...options }),

  patch: <T>(path: string, body?: unknown, options?: RequestOptions) =>
    request<T>(path, { method: 'PATCH', body, ...options }),

  put: <T>(path: string, body?: unknown, options?: RequestOptions) =>
    request<T>(path, { method: 'PUT', body, ...options }),

  delete: <T>(path: string, options?: RequestOptions) =>
    request<T>(path, { method: 'DELETE', ...options }),

  /**
   * Upload a file using multipart/form-data.
   * Do not set Content-Type manually — the browser sets it with the correct boundary.
   */
  upload: async <T>(path: string, formData: FormData): Promise<T> => {
    const res = await fetch(`${BASE_URL}${path}`, {
      method: 'POST',
      credentials: 'include',
      body: formData,
    });
    if (!res.ok) {
      const body = await res.json().catch(() => null);
      throw new Error(extractErrorMessage(body, res.statusText));
    }
    return res.json() as Promise<T>;
  },
};

/**
 * Stream an SSE response from the API.
 * Calls onChunk for each data line, onDone when the stream closes.
 */
export async function streamRequest(
  path: string,
  body: unknown,
  onChunk: (chunk: string) => void,
  onDone: () => void,
  signal?: AbortSignal,
): Promise<void> {
  const response = await fetch(`${BASE_URL}${path}`, {
    method: 'POST',
    credentials: 'include',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(body),
    signal,
  });

  if (!response.ok || !response.body) {
    const body = await response.json().catch(() => null);
    throw new Error(extractErrorMessage(body, response.statusText));
  }

  const reader = response.body.getReader();
  const decoder = new TextDecoder();
  let buffer = '';

  const processEventBlock = (eventBlock: string) => {
    if (!eventBlock.trim()) return;

    const lines = eventBlock.split('\n');
    let eventType = 'message';
    const dataLines: string[] = [];

    for (const rawLine of lines) {
      const line = rawLine.replace(/\r$/, '');
      if (line.startsWith('event:')) {
        eventType = line.slice(6).trim();
        continue;
      }
      if (line.startsWith('data:')) {
        dataLines.push(line.slice(5).trimStart());
      }
    }

    if (eventType === 'done') {
      return;
    }

    if (dataLines.length > 0) {
      // Preserve multi-line payloads (e.g., markdown tables).
      onChunk(dataLines.join('\n'));
    }
  };

  while (true) {
    const { done, value } = await reader.read();
    if (done) {
      if (buffer.trim()) {
        processEventBlock(buffer);
      }
      break;
    }

    // Normalize CRLF to LF so event-boundary detection works consistently.
    buffer += decoder.decode(value, { stream: true }).replace(/\r\n/g, '\n');

    // SSE events are separated by an empty line.
    let eventBoundaryIndex = buffer.indexOf('\n\n');
    while (eventBoundaryIndex !== -1) {
      const eventBlock = buffer.slice(0, eventBoundaryIndex);
      processEventBlock(eventBlock);
      buffer = buffer.slice(eventBoundaryIndex + 2);
      eventBoundaryIndex = buffer.indexOf('\n\n');
    }
  }

  onDone();
}

/**
 * Auth endpoints
 */
export async function login(email: string, password: string): Promise<User> {
  return api.post<User>('/auth/login', { email, password });
}

export async function getCurrentUser(): Promise<User> {
  return api.get<User>('/auth/me');
}

export async function register(email: string, password: string): Promise<User> {
  return api.post<User>('/auth/register', { email, password });
}

export async function logout(): Promise<void> {
  return api.post<void>('/auth/logout');
}

/**
 * Chat thread endpoints
 */
export async function createThread(title?: string): Promise<Thread> {
  return api.post<Thread>('/chat/threads', { title });
}

export async function updateThread(threadId: string, title: string): Promise<Thread> {
  return api.patch<Thread>(`/chat/threads/${threadId}`, { title });
}

export async function deleteThread(threadId: string): Promise<void> {
  return api.delete<void>(`/chat/threads/${threadId}`);
}

export async function getThreads(): Promise<Thread[]> {
  return api.get<Thread[]>('/chat/threads');
}

export async function getMessages(threadId: string): Promise<Message[]> {
  return api.get<Message[]>(`/chat/threads/${threadId}/messages`);
}

/**
 * Send message to a thread with streaming response.
 * Accepts optional attachment IDs (returned by uploadAttachment) to include.
 */
export async function sendMessageToThread(
  threadId: string,
  message: string,
  onChunk: (chunk: string) => void,
  signal?: AbortSignal,
  attachmentIds: string[] = [],
  responseMode: ChatResponseMode = 'llm_content',
): Promise<void> {
  const payload = {
    thread_id: threadId,
    message,
    attachment_ids: attachmentIds,
    response_mode: responseMode,
  };
  await streamRequest('/chat/send', payload, onChunk, () => undefined, signal);
}

/**
 * Upload a single attachment file. Returns the backend attachment record.
 */
export async function uploadAttachment(file: File): Promise<{ id: string; url: string; attachment_type: string }> {
  const form = new FormData();
  form.append('file', file);
  return api.upload<{ id: string; url: string; attachment_type: string }>('/attachments/upload', form);
}

/**
 * Legacy: Send message without thread (for backward compatibility)
 */
export async function sendMessage(
  message: string,
  history: ChatMessage[],
  onChunk: (chunk: string) => void,
  signal?: AbortSignal,
): Promise<void> {
  const payload: ChatRequest = {
    message,
    history: history.map((item) => ({ role: item.role, content: item.content })),
  };

  await streamRequest('/chat', payload, onChunk, () => undefined, signal);
}

/**
 * RAG endpoints
 */
export async function uploadAndIndexPDF(file: File): Promise<{ id: string; attachment_id: string; filename: string; indexed: boolean; message: string }> {
  const form = new FormData();
  form.append('file', file);
  return api.upload<{ id: string; attachment_id: string; filename: string; indexed: boolean; message: string }>('/rag/pdf/upload', form);
}

export async function getUserPDFDocuments(): Promise<Array<{ id: string; user_id: string; attachment_id: string; filename: string; original_filename: string; indexed: boolean; created_at: string; updated_at: string }>> {
  return api.get<Array<{ id: string; user_id: string; attachment_id: string; filename: string; original_filename: string; indexed: boolean; created_at: string; updated_at: string }>>('/rag/pdf/documents');
}

export async function queryPDFsWithRAG(
  query: string,
  onChunk: (chunk: string) => void,
  signal?: AbortSignal,
): Promise<void> {
  const payload = { query };
  await streamRequest('/rag/query', payload, onChunk, () => undefined, signal);
}

export async function deletePDFDocument(pdfDocId: string): Promise<{ message: string }> {
  return api.delete<{ message: string }>(`/rag/pdf/${pdfDocId}`);
}

/**
 * Database search endpoint: converts natural language into safe read-only SQL.
 */
export async function runDbSearch(query: string): Promise<DbSearchResponse> {
  return api.post<DbSearchResponse>('/db-search/query', { query });
}

export async function runSheetQuery(input: {
  question: string;
  sourceType: SheetQuerySourceType;
  file?: File | null;
  googleSheetReference?: string;
  worksheetName?: string;
}): Promise<SheetQueryResponse> {
  const form = new FormData();
  form.append('question', input.question);
  form.append('source_type', input.sourceType);

  if (input.file) {
    form.append('file', input.file);
  }
  if (input.googleSheetReference) {
    form.append('google_sheet_reference', input.googleSheetReference);
  }
  if (input.worksheetName) {
    form.append('worksheet_name', input.worksheetName);
  }

  return api.upload<SheetQueryResponse>('/sheet-query/query', form);
}

export async function streamResearchDigest(
  input: ResearchDigestInput,
  onEvent: (event: ResearchDigestStreamEvent) => void,
  signal?: AbortSignal,
): Promise<void> {
  const response = await fetch(`${BASE_URL}/research-digest/stream`, {
    method: 'POST',
    credentials: 'include',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(input),
    signal,
  });

  if (!response.ok || !response.body) {
    const body = await response.json().catch(() => null);
    throw new Error(extractErrorMessage(body, response.statusText));
  }

  const reader = response.body.getReader();
  const decoder = new TextDecoder();
  let buffer = '';

  const processEventBlock = (eventBlock: string) => {
    if (!eventBlock.trim()) return;

    const lines = eventBlock.split('\n');
    let eventType = 'message';
    const dataLines: string[] = [];

    for (const rawLine of lines) {
      const line = rawLine.replace(/\r$/, '');
      if (line.startsWith('event:')) {
        eventType = line.slice(6).trim();
        continue;
      }
      if (line.startsWith('data:')) {
        dataLines.push(line.slice(5).trimStart());
      }
    }

    if (eventType === 'done') {
      onEvent({ type: 'done' });
      return;
    }

    const rawData = dataLines.join('\n');
    let payload: unknown = rawData;
    if (rawData) {
      try {
        payload = JSON.parse(rawData);
      } catch {
        payload = { message: rawData };
      }
    }

    onEvent({ type: eventType as ResearchDigestStreamEvent['type'], payload });
  };

  while (true) {
    const { done, value } = await reader.read();
    if (done) {
      if (buffer.trim()) {
        processEventBlock(buffer);
      }
      break;
    }

    buffer += decoder.decode(value, { stream: true }).replace(/\r\n/g, '\n');
    let eventBoundaryIndex = buffer.indexOf('\n\n');
    while (eventBoundaryIndex !== -1) {
      const eventBlock = buffer.slice(0, eventBoundaryIndex);
      processEventBlock(eventBlock);
      buffer = buffer.slice(eventBoundaryIndex + 2);
      eventBoundaryIndex = buffer.indexOf('\n\n');
    }
  }
}

/**
 * Project 12 — MCP Research: identical SSE contract to streamResearchDigest
 * but backed by the MCP arxiv-research-tools server.
 */
export async function streamMcpResearch(
  input: ResearchDigestInput,
  onEvent: (event: ResearchDigestStreamEvent) => void,
  signal?: AbortSignal,
): Promise<void> {
  const response = await fetch(`${BASE_URL}/mcp-research/stream`, {
    method: 'POST',
    credentials: 'include',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(input),
    signal,
  });

  if (!response.ok || !response.body) {
    const body = await response.json().catch(() => null);
    throw new Error(extractErrorMessage(body, response.statusText));
  }

  const reader = response.body.getReader();
  const decoder = new TextDecoder();
  let buffer = '';

  const processEventBlock = (eventBlock: string) => {
    if (!eventBlock.trim()) return;

    const lines = eventBlock.split('\n');
    let eventType = 'message';
    const dataLines: string[] = [];

    for (const rawLine of lines) {
      const line = rawLine.replace(/\r$/, '');
      if (line.startsWith('event:')) {
        eventType = line.slice(6).trim();
        continue;
      }
      if (line.startsWith('data:')) {
        dataLines.push(line.slice(5).trimStart());
      }
    }

    if (eventType === 'done') {
      onEvent({ type: 'done' });
      return;
    }

    const rawData = dataLines.join('\n');
    let payload: unknown = rawData;
    if (rawData) {
      try {
        payload = JSON.parse(rawData);
      } catch {
        payload = { message: rawData };
      }
    }

    onEvent({ type: eventType as ResearchDigestStreamEvent['type'], payload });
  };

  while (true) {
    const { done, value } = await reader.read();
    if (done) {
      if (buffer.trim()) {
        processEventBlock(buffer);
      }
      break;
    }

    buffer += decoder.decode(value, { stream: true }).replace(/\r\n/g, '\n');
    let eventBoundaryIndex = buffer.indexOf('\n\n');
    while (eventBoundaryIndex !== -1) {
      const eventBlock = buffer.slice(0, eventBoundaryIndex);
      processEventBlock(eventBlock);
      buffer = buffer.slice(eventBoundaryIndex + 2);
      eventBoundaryIndex = buffer.indexOf('\n\n');
    }
  }
}

/**
 * Tic Tac Toe game endpoints
 */
export async function createTicTacToeGame(): Promise<TicTacToeState> {
  return api.post<TicTacToeState>('/tic-tac-toe/games', {});
}

export async function listTicTacToeGames(): Promise<TicTacToeState[]> {
  return api.get<TicTacToeState[]>('/tic-tac-toe/games');
}

export async function getTicTacToeGame(gameId: string): Promise<TicTacToeState> {
  return api.get<TicTacToeState>(`/tic-tac-toe/games/${gameId}`);
}

export async function makeTicTacToeMove(gameId: string, position: number): Promise<TicTacToeMoveResponse> {
  return api.post<TicTacToeMoveResponse>(`/tic-tac-toe/games/${gameId}/move`, { position });
}

export async function quitTicTacToeGame(gameId: string): Promise<TicTacToeState> {
  return api.post<TicTacToeState>(`/tic-tac-toe/games/${gameId}/quit`, {});
}
