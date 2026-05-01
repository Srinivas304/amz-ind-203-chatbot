/**
 * Centralised API client.
 * All requests go through this file — never call fetch directly in components.
 * The Vite dev server proxies /api/* to http://localhost:8000.
 */

import type { ChatMessage, ChatRequest, User, Thread, Message } from '../types';

const BASE_URL = import.meta.env.VITE_API_BASE_URL ?? '/api';

type RequestOptions = Omit<RequestInit, 'body'> & {
  body?: unknown;
};

async function request<T>(path: string, options: RequestOptions = {}): Promise<T> {
  const { body, headers, ...rest } = options;

  const response = await fetch(`${BASE_URL}${path}`, {
    credentials: 'include', // send httpOnly cookie with every request
    headers: {
      ...(body !== undefined ? { 'Content-Type': 'application/json' } : {}),
      ...headers,
    },
    body: body !== undefined ? JSON.stringify(body) : undefined,
    ...rest,
  });

  if (!response.ok) {
    const detail = await response.json().catch(() => ({ message: response.statusText }));
    throw new Error(detail?.message ?? response.statusText);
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
      const detail = await res.json().catch(() => ({ message: res.statusText }));
      throw new Error(detail?.message ?? res.statusText);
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
    const detail = await response.json().catch(() => ({ message: response.statusText }));
    throw new Error(detail?.message ?? response.statusText);
  }

  const reader = response.body.getReader();
  const decoder = new TextDecoder();

  while (true) {
    const { done, value } = await reader.read();
    if (done) break;
    const text = decoder.decode(value, { stream: true });
    for (const line of text.split('\n')) {
      if (line.startsWith('data: ')) {
        onChunk(line.slice(6));
      }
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
 * Send message to a thread with streaming response
 */
export async function sendMessageToThread(
  threadId: string,
  message: string,
  onChunk: (chunk: string) => void,
  signal?: AbortSignal,
): Promise<void> {
  const payload = { thread_id: threadId, message };
  await streamRequest('/chat/send', payload, onChunk, () => undefined, signal);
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
