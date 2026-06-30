import { useState } from 'react';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import { Login } from '../components/auth/Login';
import { ChatWindow } from '../components/chat/ChatWindow';
import { DbSearchPanel } from '../components/db/DbSearchPanel';
import { logout, getThreads, createThread, getCurrentUser, updateThread, deleteThread } from '../lib/api';
import type { User, Thread } from '../types';

export default function ChatPage() {
  const queryClient = useQueryClient();
  const [currentUser, setCurrentUser] = useState<User | null>(null);
  const [selectedThreadId, setSelectedThreadId] = useState<string | null>(null);
  const [isCreatingThread, setIsCreatingThread] = useState(false);
  const [activeView, setActiveView] = useState<'chat' | 'db-search'>('chat');

  const { data: currentUserData, isLoading: isLoadingCurrentUser } = useQuery({
    queryKey: ['current-user'],
    queryFn: getCurrentUser,
    retry: false,
    refetchOnWindowFocus: false,
  });

  const activeUser = currentUser ?? currentUserData ?? null;

  // Fetch threads when user is logged in
  const { data: threads = [], refetch: refetchThreads } = useQuery({
    queryKey: ['threads'],
    queryFn: getThreads,
    enabled: !!activeUser,
    refetchOnWindowFocus: false,
  });

  const selectedThread = selectedThreadId
    ? threads.find((thread) => thread.id === selectedThreadId) ?? null
    : threads[0] ?? null;

  const handleLogin = (user: User) => {
    setCurrentUser(user);
    queryClient.setQueryData(['current-user'], user);
    setSelectedThreadId(null);
  };

  const handleLogout = async () => {
    try {
      await logout();
      setCurrentUser(null);
      queryClient.setQueryData(['current-user'], null);
      queryClient.setQueryData(['threads'], []);
      setSelectedThreadId(null);
    } catch (error) {
      console.error('Logout failed:', error);
    }
  };

  const handleNewThread = async () => {
    if (!activeUser) return;
    
    setIsCreatingThread(true);
    try {
      const newThread = await createThread();
      setSelectedThreadId(newThread.id);
      await refetchThreads();
    } catch (error) {
      console.error('Failed to create thread:', error);
    } finally {
      setIsCreatingThread(false);
    }
  };

  const selectThread = (thread: Thread) => {
    setSelectedThreadId(thread.id);
  };

  const handleRenameThread = async (thread: Thread) => {
    const nextTitle = window.prompt('Rename thread', thread.title || 'Untitled');
    if (!nextTitle || !nextTitle.trim()) {
      return;
    }

    try {
      const updatedThread = await updateThread(thread.id, nextTitle.trim());
      setSelectedThreadId(updatedThread.id);
      await refetchThreads();
    } catch (error) {
      console.error('Failed to rename thread:', error);
    }
  };

  const handleDeleteThread = async (thread: Thread) => {
    const confirmed = window.confirm(`Delete thread "${thread.title || 'Untitled'}"?`);
    if (!confirmed) {
      return;
    }

    try {
      await deleteThread(thread.id);
      if (selectedThreadId === thread.id) {
        setSelectedThreadId(null);
      }
      await refetchThreads();
    } catch (error) {
      console.error('Failed to delete thread:', error);
    }
  };

  if (isLoadingCurrentUser && !activeUser) {
    return (
      <div className="flex h-screen items-center justify-center bg-linear-to-br from-gray-900 to-gray-800">
        <p className="text-sm text-gray-300">Loading session...</p>
      </div>
    );
  }

  if (!activeUser) {
    return <Login onSuccess={handleLogin} />;
  }

  return (
    <div className="flex h-screen bg-slate-100">
      {/* Sidebar */}
      <aside className="w-64 bg-slate-900 border-r border-slate-800 flex flex-col">
        {/* User Info */}
        <div className="p-4 border-b border-slate-800">
          <div className="flex items-center justify-between">
            <div>
              <p className="text-sm text-slate-400">Signed in as</p>
              <p className="text-white font-semibold truncate">{activeUser.email}</p>
            </div>
            <button
              onClick={handleLogout}
              className="text-slate-400 hover:text-red-400 transition-colors text-sm font-medium"
              title="Logout"
            >
              ⎋
            </button>
          </div>
        </div>

        {/* New Chat Button */}
        <button
          onClick={handleNewThread}
          disabled={isCreatingThread}
          className="m-4 px-4 py-2 bg-blue-600 hover:bg-blue-700 disabled:bg-blue-800 text-white font-semibold rounded-lg transition-colors"
        >
          {isCreatingThread ? 'Creating...' : '+ New Chat'}
        </button>

        {/* Threads List */}
        <div className="flex-1 overflow-y-auto">
          {threads.length === 0 ? (
            <div className="p-4 text-center">
              <p className="text-slate-400 text-sm">No threads yet</p>
              <p className="text-slate-500 text-xs mt-2">Create one to get started</p>
            </div>
          ) : (
            <nav className="space-y-1 p-2">
              {threads.map((thread) => (
                <div
                  key={thread.id}
                  className={`rounded-lg px-3 py-2 transition-colors ${
                    selectedThread?.id === thread.id
                      ? 'bg-slate-700 text-white'
                      : 'text-slate-300 hover:bg-slate-800'
                  }`}
                >
                  <button onClick={() => selectThread(thread)} className="w-full text-left">
                    <p className="truncate font-medium text-sm">{thread.title || 'Untitled'}</p>
                    <p className="text-xs text-slate-500 truncate">
                      {new Date(thread.created_at).toLocaleDateString()}
                    </p>
                  </button>
                  <div className="mt-2 flex gap-2 text-xs">
                    <button
                      onClick={() => handleRenameThread(thread)}
                      className="rounded bg-slate-800 px-2 py-1 text-slate-200 hover:bg-slate-700"
                    >
                      Rename
                    </button>
                    <button
                      onClick={() => handleDeleteThread(thread)}
                      className="rounded bg-red-900 px-2 py-1 text-red-100 hover:bg-red-800"
                    >
                      Delete
                    </button>
                  </div>
                </div>
              ))}
            </nav>
          )}
        </div>
      </aside>

      {/* Main Chat Area */}
      <main className="flex-1 flex flex-col bg-slate-100 p-4 md:p-6">
        <div className="mb-3 flex items-center justify-end gap-2">
          <a
            href="/research-digest-agent"
            target="_blank"
            rel="noreferrer"
            className="rounded-md border border-emerald-300 bg-white px-3 py-1.5 text-sm font-semibold text-emerald-700 transition-colors hover:bg-emerald-50"
          >
            Research Digest Agent ↗
          </a>
          <a
            href="/mcp-research-agent"
            className="rounded-md border border-violet-300 bg-white px-3 py-1.5 text-sm font-semibold text-violet-700 transition-colors hover:bg-violet-50"
          >
            MCP Research Agent ↗
          </a>
          <a
            href="/csv-google-sheets-query-agent"
            target="_blank"
            rel="noreferrer"
            className="rounded-md border border-slate-300 bg-white px-3 py-1.5 text-sm font-semibold text-slate-700 transition-colors hover:bg-slate-200"
          >
            CSV / Sheets Agent ↗
          </a>
          <a
            href="/ai-ticket-automation"
            className="rounded-md border border-cyan-300 bg-white px-3 py-1.5 text-sm font-semibold text-cyan-700 transition-colors hover:bg-cyan-50"
          >
            Ticket Automation ↗
          </a>
          <a
            href="/tic-tac-toe-agent"
            target="_blank"
            rel="noreferrer"
            className="rounded-md border border-blue-300 bg-white px-3 py-1.5 text-sm font-semibold text-blue-700 transition-colors hover:bg-blue-50"
          >
            Tic Tac Toe ↗
          </a>
          <button
            type="button"
            onClick={() => setActiveView('chat')}
            className={`rounded-md px-3 py-1.5 text-sm font-semibold transition-colors ${
              activeView === 'chat' ? 'bg-slate-800 text-white' : 'bg-white text-slate-700 hover:bg-slate-200'
            }`}
          >
            Chat
          </button>
          <button
            type="button"
            onClick={() => setActiveView('db-search')}
            className={`rounded-md px-3 py-1.5 text-sm font-semibold transition-colors ${
              activeView === 'db-search' ? 'bg-blue-600 text-white' : 'bg-white text-slate-700 hover:bg-slate-200'
            }`}
          >
            DB Serach
          </button>
        </div>

        {activeView === 'db-search' ? (
          <DbSearchPanel />
        ) : selectedThread ? (
          <ChatWindow threadId={selectedThread.id} onMessagesSaved={async () => { await refetchThreads(); }} />
        ) : (
          <div className="flex h-full items-center justify-center">
            <div className="text-center">
              <p className="mb-2 text-lg font-semibold text-slate-600">Select a thread or create a new one</p>
              <p className="text-sm text-slate-500">Click "+ New Chat" in the sidebar to start</p>
            </div>
          </div>
        )}
      </main>
    </div>
  );
}
