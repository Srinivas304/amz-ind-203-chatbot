import axios from 'axios';

import type {
  TicketCreateResponse,
  TicketListResponse,
  TicketStatus,
  TicketTableRecord,
} from '../types';

const apiClient = axios.create({
  baseURL: import.meta.env.VITE_API_BASE_URL ?? '/api',
  withCredentials: true,
  headers: {
    'Content-Type': 'application/json',
  },
});

function mapAxiosError(error: unknown): never {
  if (axios.isAxiosError(error)) {
    const detail = (error.response?.data as { detail?: { message?: string } } | undefined)?.detail;
    if (detail?.message) {
      throw new Error(detail.message);
    }
    if (typeof error.response?.data?.message === 'string') {
      throw new Error(error.response.data.message);
    }
  }
  throw error instanceof Error ? error : new Error('Request failed');
}

export async function createTicket(message: string, userEmail: string): Promise<TicketCreateResponse> {
  try {
    const { data } = await apiClient.post<TicketCreateResponse>('/tickets/create', {
      user_email: userEmail,
      message,
    });
    return data;
  } catch (error) {
    return mapAxiosError(error);
  }
}

export async function closeTicket(ticketId: number): Promise<{ success: boolean; message: string; ticket_id: number }> {
  try {
    const { data } = await apiClient.post<{ success: boolean; message: string; ticket_id: number }>(
      `/tickets/${ticketId}/close`,
    );
    return data;
  } catch (error) {
    return mapAxiosError(error);
  }
}

export async function updateTicketStatus(ticketId: number, status: TicketStatus): Promise<TicketTableRecord> {
  try {
    const { data } = await apiClient.patch<TicketTableRecord>(`/tickets/${ticketId}/status`, { status });
    return data;
  } catch (error) {
    return mapAxiosError(error);
  }
}

export async function fetchTickets(status?: TicketStatus, sortPriority = false): Promise<TicketListResponse> {
  try {
    const { data } = await apiClient.get<TicketListResponse>('/tickets', {
      params: {
        status,
        sort_priority: sortPriority,
      },
    });
    return data;
  } catch (error) {
    return mapAxiosError(error);
  }
}
