import { useEffect, useMemo, useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';

import { Login } from '../components/auth/Login';
import { PriorityBadge } from '../components/tickets/PriorityBadge';
import { StatusSelect } from '../components/tickets/StatusSelect';
import { Toast } from '../components/tickets/Toast';
import { getCurrentUser } from '../lib/api';
import { closeTicket, createTicket, fetchTickets, updateTicketStatus } from '../lib/ticketApi';
import type { TicketStatus, User } from '../types';

interface ToastState {
  kind: 'success' | 'error';
  message: string;
}

const statusOptions: Array<TicketStatus | 'All'> = ['All', 'Open', 'In Progress', 'Resolved', 'Closed'];
const PAGE_SIZE = 5;

export function TicketAutomationPage() {
  const queryClient = useQueryClient();
  const [currentUser, setCurrentUser] = useState<User | null>(null);
  const [activeTab, setActiveTab] = useState<'create' | 'history'>('create');
  const [recipientEmail, setRecipientEmail] = useState('');
  const [issue, setIssue] = useState('');
  const [statusFilter, setStatusFilter] = useState<TicketStatus | 'All'>('All');
  const [currentPage, setCurrentPage] = useState(1);
  const [toast, setToast] = useState<ToastState | null>(null);

  const { data: currentUserData, isLoading: isLoadingCurrentUser } = useQuery({
    queryKey: ['current-user'],
    queryFn: getCurrentUser,
    retry: false,
    refetchOnWindowFocus: false,
  });

  const activeUser = currentUser ?? currentUserData ?? null;

  const { data: ticketList, isLoading: ticketsLoading } = useQuery({
    queryKey: ['tickets', statusFilter],
    queryFn: () => fetchTickets(statusFilter === 'All' ? undefined : statusFilter),
    enabled: !!activeUser,
    refetchInterval: 12000,
    refetchOnWindowFocus: true,
  });

  const createMutation = useMutation({
    mutationFn: (payload: { message: string; userEmail: string }) => createTicket(payload.message, payload.userEmail),
    onSuccess: () => {
      setIssue('');
      setToast({ kind: 'success', message: 'Ticket created successfully. Automation workflow started.' });
      queryClient.invalidateQueries({ queryKey: ['tickets'] });
    },
    onError: (error) => {
      const message = error instanceof Error ? error.message : 'Unable to create ticket.';
      setToast({ kind: 'error', message });
    },
  });

  const closeMutation = useMutation({
    mutationFn: (ticketId: number) => closeTicket(ticketId),
    onSuccess: () => {
      setToast({ kind: 'success', message: 'Close workflow triggered and status updated.' });
      queryClient.invalidateQueries({ queryKey: ['tickets'] });
    },
    onError: (error) => {
      const message = error instanceof Error ? error.message : 'Unable to close ticket.';
      setToast({ kind: 'error', message });
    },
  });

  const statusMutation = useMutation({
    mutationFn: ({ ticketId, status }: { ticketId: number; status: TicketStatus }) =>
      updateTicketStatus(ticketId, status),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['tickets'] });
    },
    onError: (error) => {
      const message = error instanceof Error ? error.message : 'Unable to update status.';
      setToast({ kind: 'error', message });
    },
  });

  const countSummary = useMemo(() => {
    const rows = ticketList?.tickets ?? [];
    return {
      total: rows.length,
      open: rows.filter((item) => item.status === 'Open').length,
      inProgress: rows.filter((item) => item.status === 'In Progress').length,
      closed: rows.filter((item) => item.status === 'Closed').length,
    };
  }, [ticketList?.tickets]);

  const tickets = ticketList?.tickets ?? [];
  const totalPages = Math.max(1, Math.ceil(tickets.length / PAGE_SIZE));

  const paginatedTickets = useMemo(() => {
    const start = (currentPage - 1) * PAGE_SIZE;
    return tickets.slice(start, start + PAGE_SIZE);
  }, [tickets, currentPage]);

  useEffect(() => {
    setCurrentPage(1);
  }, [statusFilter]);

  useEffect(() => {
    if (currentPage > totalPages) {
      setCurrentPage(totalPages);
    }
  }, [currentPage, totalPages]);

  const handleLogin = (user: User) => {
    setCurrentUser(user);
    setRecipientEmail(user.email);
    queryClient.setQueryData(['current-user'], user);
  };

  const effectiveEmail = recipientEmail || activeUser?.email || '';

  const handleCreateTicket = () => {
    if (!activeUser || !issue.trim() || !effectiveEmail.trim()) return;
    createMutation.mutate({
      message: issue.trim(),
      userEmail: effectiveEmail.trim(),
    });
  };

  const handleStatusChange = (ticketId: number, status: TicketStatus) => {
    if (status === 'Closed') {
      closeMutation.mutate(ticketId);
      return;
    }
    statusMutation.mutate({ ticketId, status });
  };

  if (isLoadingCurrentUser && !activeUser) {
    return (
      <div className="flex h-screen items-center justify-center bg-slate-950">
        <div className="h-10 w-10 animate-spin rounded-full border-4 border-cyan-300 border-t-cyan-700" />
      </div>
    );
  }

  if (!activeUser) {
    return <Login onSuccess={handleLogin} />;
  }

  return (
    <div
      className="min-h-screen bg-linear-to-br from-slate-100 via-cyan-50 to-amber-50 pb-8 text-slate-900"
      style={{ fontFamily: '"Space Grotesk", "Segoe UI", sans-serif' }}
    >
      {toast ? <Toast kind={toast.kind} message={toast.message} onClose={() => setToast(null)} /> : null}

      <header className="border-b border-cyan-200 bg-white/85 backdrop-blur-md">
        <div className="mx-auto flex w-full max-w-7xl flex-col gap-3 px-4 py-6 md:flex-row md:items-end md:justify-between md:px-6">
          <div>
            <p className="text-xs font-semibold uppercase tracking-wider text-cyan-700">Support Automation Hub</p>
            <h1 className="mt-1 text-3xl font-bold tracking-tight text-slate-900">AI Ticket Automation</h1>
            <p className="mt-2 max-w-2xl text-sm text-slate-600">
              Submit issues in natural language. Gemini classifies priority and category, n8n automates database updates,
              and Gmail notifications are sent instantly.
            </p>
          </div>
          <a
            href="/"
            className="inline-flex items-center justify-center rounded-xl bg-slate-900 px-4 py-2 text-sm font-semibold text-white transition-colors hover:bg-slate-700"
          >
            Return to Chat
          </a>
        </div>
      </header>

      <main className="mx-auto mt-6 grid w-full max-w-7xl gap-6 px-4 md:px-6 lg:grid-cols-[1.1fr_1.9fr]">
        <section className="rounded-2xl border border-cyan-200 bg-white/95 p-5 shadow-sm">
          <div className="mb-4 flex rounded-xl bg-slate-100 p-1">
            <button
              onClick={() => setActiveTab('create')}
              className={`w-1/2 rounded-lg px-4 py-2 text-sm font-semibold transition-all ${
                activeTab === 'create' ? 'bg-white text-slate-900 shadow-xs' : 'text-slate-600 hover:text-slate-900'
              }`}
            >
              Create Ticket
            </button>
            <button
              onClick={() => setActiveTab('history')}
              className={`w-1/2 rounded-lg px-4 py-2 text-sm font-semibold transition-all ${
                activeTab === 'history' ? 'bg-white text-slate-900 shadow-xs' : 'text-slate-600 hover:text-slate-900'
              }`}
            >
              My Tickets
            </button>
          </div>

          {activeTab === 'create' ? (
            <div className="space-y-4">
              <div>
                <label className="mb-2 block text-xs font-semibold uppercase tracking-wide text-slate-500">
                  Issue Description
                </label>
                <textarea
                  value={issue}
                  onChange={(event) => setIssue(event.target.value)}
                  placeholder="Example: Login page returns 500 when using SSO credentials."
                  rows={7}
                  className="w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm text-slate-900 focus:border-cyan-600 focus:outline-hidden"
                />
              </div>
              <button
                onClick={handleCreateTicket}
                disabled={createMutation.isPending || issue.trim().length < 6}
                className="inline-flex w-full items-center justify-center gap-2 rounded-lg bg-cyan-700 px-4 py-3 text-sm font-semibold text-white transition-colors hover:bg-cyan-800 disabled:bg-cyan-400"
              >
                {createMutation.isPending ? (
                  <>
                    <span className="h-4 w-4 animate-spin rounded-full border-2 border-white border-t-cyan-700" />
                    Creating Ticket...
                  </>
                ) : (
                  'Submit Ticket'
                )}
              </button>
            </div>
          ) : (
            <div className="space-y-4">
              <div className="grid grid-cols-2 gap-3">
                <article className="rounded-xl border border-slate-200 bg-slate-50 p-3">
                  <p className="text-xs text-slate-500">Total</p>
                  <p className="text-2xl font-bold text-slate-900">{countSummary.total}</p>
                </article>
                <article className="rounded-xl border border-slate-200 bg-slate-50 p-3">
                  <p className="text-xs text-slate-500">Open</p>
                  <p className="text-2xl font-bold text-cyan-700">{countSummary.open}</p>
                </article>
                <article className="rounded-xl border border-slate-200 bg-slate-50 p-3">
                  <p className="text-xs text-slate-500">In Progress</p>
                  <p className="text-2xl font-bold text-amber-700">{countSummary.inProgress}</p>
                </article>
                <article className="rounded-xl border border-slate-200 bg-slate-50 p-3">
                  <p className="text-xs text-slate-500">Closed</p>
                  <p className="text-2xl font-bold text-emerald-700">{countSummary.closed}</p>
                </article>
              </div>

              <div>
                <label className="mb-2 block text-xs font-semibold uppercase tracking-wide text-slate-500">Filter</label>
                <select
                  value={statusFilter}
                  onChange={(event) => setStatusFilter(event.target.value as TicketStatus | 'All')}
                  className="w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm text-slate-700"
                >
                  {statusOptions.map((statusOption) => (
                    <option key={statusOption} value={statusOption}>
                      {statusOption}
                    </option>
                  ))}
                </select>
              </div>
            </div>
          )}
        </section>

        <section className="overflow-hidden rounded-2xl border border-slate-200 bg-white/95 shadow-sm">
          <div className="flex items-center justify-between border-b border-slate-200 px-4 py-3">
            <h2 className="text-lg font-semibold text-slate-900">Ticket History</h2>
            {ticketsLoading ? <span className="text-xs text-slate-500">Refreshing...</span> : null}
          </div>

          <div className="overflow-x-auto">
            <table className="min-w-full divide-y divide-slate-200 text-left">
              <thead className="bg-slate-50">
                <tr>
                  <th className="px-4 py-3 text-xs font-semibold uppercase tracking-wide text-slate-600">Ticket ID</th>
                  <th className="px-4 py-3 text-xs font-semibold uppercase tracking-wide text-slate-600">Issue</th>
                  <th className="px-4 py-3 text-xs font-semibold uppercase tracking-wide text-slate-600">Category</th>
                  <th className="px-4 py-3 text-xs font-semibold uppercase tracking-wide text-slate-600">Priority</th>
                  <th className="px-4 py-3 text-xs font-semibold uppercase tracking-wide text-slate-600">Status</th>
                  <th className="px-4 py-3 text-xs font-semibold uppercase tracking-wide text-slate-600">Created</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100 bg-white">
                {paginatedTickets.map((ticket) => (
                  <tr key={ticket.ticket_id} className="align-top hover:bg-slate-50">
                    <td className="px-4 py-3 text-sm font-semibold text-slate-700">#{ticket.ticket_id}</td>
                    <td className="max-w-xs px-4 py-3 text-sm text-slate-700">
                      <p className="line-clamp-2">{ticket.issue}</p>
                    </td>
                    <td className="px-4 py-3 text-sm text-slate-700">{ticket.category}</td>
                    <td className="px-4 py-3"><PriorityBadge priority={ticket.priority} /></td>
                    <td className="px-4 py-3">
                      <StatusSelect
                        value={ticket.status}
                        disabled={closeMutation.isPending || statusMutation.isPending}
                        onChange={(value) => handleStatusChange(ticket.ticket_id, value)}
                      />
                    </td>
                    <td className="px-4 py-3 text-sm text-slate-600">{new Date(ticket.created_at).toLocaleString()}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>

          {!ticketsLoading && tickets.length > 0 ? (
            <div className="flex items-center justify-between border-t border-slate-200 px-4 py-3 text-sm text-slate-600">
              <span>
                Showing {(currentPage - 1) * PAGE_SIZE + 1}-{Math.min(currentPage * PAGE_SIZE, tickets.length)} of {tickets.length}
              </span>
              <div className="flex items-center gap-2">
                <button
                  onClick={() => setCurrentPage((page) => Math.max(1, page - 1))}
                  disabled={currentPage === 1}
                  className="rounded-md border border-slate-300 px-3 py-1 text-xs font-semibold text-slate-700 disabled:cursor-not-allowed disabled:opacity-50"
                >
                  Previous
                </button>
                <span className="text-xs font-semibold text-slate-700">
                  Page {currentPage} of {totalPages}
                </span>
                <button
                  onClick={() => setCurrentPage((page) => Math.min(totalPages, page + 1))}
                  disabled={currentPage === totalPages}
                  className="rounded-md border border-slate-300 px-3 py-1 text-xs font-semibold text-slate-700 disabled:cursor-not-allowed disabled:opacity-50"
                >
                  Next
                </button>
              </div>
            </div>
          ) : null}

          {!ticketsLoading && tickets.length === 0 ? (
            <div className="p-8 text-center text-sm text-slate-500">No tickets found for the selected filter.</div>
          ) : null}
        </section>
      </main>
    </div>
  );
}
