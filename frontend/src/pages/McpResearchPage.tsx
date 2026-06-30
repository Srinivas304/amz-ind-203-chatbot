import { useMemo, useRef, useState } from 'react';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import ReactMarkdown from 'react-markdown';

import { Login } from '../components/auth/Login';
import { getCurrentUser, streamMcpResearch } from '../lib/api';
import type {
  ResearchDigestEventType,
  ResearchDigestInput,
  ResearchDigestPaper,
  ResearchEvidenceSummary,
  User,
} from '../types';

function parsePayloadAsObject(payload: unknown): Record<string, unknown> | null {
  if (!payload || typeof payload !== 'object') return null;
  return payload as Record<string, unknown>;
}

function asString(value: unknown): string {
  return typeof value === 'string' ? value : '';
}

function asNumber(value: unknown, fallback: number): number {
  return typeof value === 'number' && Number.isFinite(value) ? value : fallback;
}

function formatDate(value: string): string {
  if (!value) return '-';
  const parsed = new Date(value);
  if (Number.isNaN(parsed.getTime())) return value;
  return parsed.toLocaleDateString();
}

export function McpResearchPage() {
  const queryClient = useQueryClient();
  const abortRef = useRef<AbortController | null>(null);

  const [currentUser, setCurrentUser] = useState<User | null>(null);
  const [topic, setTopic] = useState('');
  const [objective, setObjective] = useState('');
  const [maxPapers, setMaxPapers] = useState(12);
  const [maxBatches, setMaxBatches] = useState(4);

  const [isRunning, setIsRunning] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [progress, setProgress] = useState<string[]>([]);
  const [evidence, setEvidence] = useState<ResearchEvidenceSummary | null>(null);
  const [papers, setPapers] = useState<ResearchDigestPaper[]>([]);
  const [sectionOrder, setSectionOrder] = useState<string[]>([]);
  const [sections, setSections] = useState<Record<string, string>>({});
  const [generatedAt, setGeneratedAt] = useState<string>('');

  const { data: currentUserData, isLoading: isLoadingCurrentUser } = useQuery({
    queryKey: ['current-user'],
    queryFn: getCurrentUser,
    retry: false,
    refetchOnWindowFocus: false,
  });

  const activeUser = currentUser ?? currentUserData ?? null;

  const handleLogin = (user: User) => {
    setCurrentUser(user);
    queryClient.setQueryData(['current-user'], user);
  };

  const resetRunState = () => {
    setError(null);
    setProgress([]);
    setEvidence(null);
    setPapers([]);
    setSectionOrder([]);
    setSections({});
    setGeneratedAt('');
  };

  const handleEvent = (type: ResearchDigestEventType, payload: unknown) => {
    const body = parsePayloadAsObject(payload);

    if (type === 'progress') {
      const message = body ? asString(body.message) : '';
      if (message) {
        setProgress((prev) => [...prev, message]);
      }
      return;
    }

    if (type === 'evidence' && body) {
      const summaryRaw = parsePayloadAsObject(body.summary) ?? body;
      setEvidence({
        papers_collected: asNumber(summaryRaw.papers_collected, 0),
        unique_categories: asNumber(summaryRaw.unique_categories, 0),
        unique_years: asNumber(summaryRaw.unique_years, 0),
        average_relevance: asNumber(summaryRaw.average_relevance, 0),
        top_relevance: asNumber(summaryRaw.top_relevance, 0),
        sufficient: Boolean(summaryRaw.sufficient),
        reason: asString(summaryRaw.reason),
      });
      return;
    }

    if (type === 'papers' && body) {
      const paperItems = Array.isArray(body.papers) ? body.papers : [];
      const mapped: ResearchDigestPaper[] = paperItems
        .map((item) => parsePayloadAsObject(item))
        .filter((item): item is Record<string, unknown> => item !== null)
        .map((item) => ({
          arxiv_id: asString(item.arxiv_id),
          title: asString(item.title),
          summary: asString(item.summary),
          authors: Array.isArray(item.authors) ? item.authors.map((a) => String(a)) : [],
          categories: Array.isArray(item.categories) ? item.categories.map((a) => String(a)) : [],
          published: asString(item.published),
          updated: asString(item.updated),
          url: asString(item.url),
          relevance_score: asNumber(item.relevance_score, 0),
        }));

      setPapers(mapped);
      return;
    }

    if (type === 'section_start' && body) {
      const section = asString(body.section);
      if (!section) return;
      setSectionOrder((prev) => (prev.includes(section) ? prev : [...prev, section]));
      setSections((prev) => (section in prev ? prev : { ...prev, [section]: '' }));
      return;
    }

    if (type === 'section_chunk' && body) {
      const section = asString(body.section);
      const chunk = asString(body.chunk);
      if (!section || !chunk) return;
      setSections((prev) => ({ ...prev, [section]: (prev[section] ?? '') + chunk }));
      return;
    }

    if (type === 'complete' && body) {
      const generated = asString(body.generated_at);
      if (generated) {
        setGeneratedAt(generated);
      }

      if (Array.isArray(body.sections)) {
        const nextSections: Record<string, string> = {};
        const nextOrder: string[] = [];

        for (const sectionItem of body.sections) {
          const parsed = parsePayloadAsObject(sectionItem);
          if (!parsed) continue;
          const section = asString(parsed.section);
          const content = asString(parsed.content);
          if (!section) continue;
          nextOrder.push(section);
          nextSections[section] = content;
        }

        if (nextOrder.length > 0) {
          setSectionOrder(nextOrder);
          setSections(nextSections);
        }
      }

      return;
    }

    if (type === 'error') {
      const message = body ? asString(body.message) : 'Failed to generate digest';
      setError(message || 'Failed to generate digest');
      setIsRunning(false);
      return;
    }

    if (type === 'done') {
      setIsRunning(false);
      abortRef.current = null;
    }
  };

  const handleSubmit = async (event: React.FormEvent) => {
    event.preventDefault();
    if (isRunning) return;

    const trimmedTopic = topic.trim();
    if (!trimmedTopic) {
      setError('Topic is required');
      return;
    }

    resetRunState();
    setIsRunning(true);

    const controller = new AbortController();
    abortRef.current = controller;

    const input: ResearchDigestInput = {
      topic: trimmedTopic,
      objective: objective.trim() || undefined,
      max_papers: maxPapers,
      max_batches: maxBatches,
    };

    try {
      await streamMcpResearch(
        input,
        (evt) => {
          handleEvent(evt.type, evt.payload);
        },
        controller.signal,
      );
    } catch (streamError) {
      if (controller.signal.aborted) {
        setProgress((prev) => [...prev, 'Digest generation stopped by user.']);
      } else {
        setError(streamError instanceof Error ? streamError.message : 'Failed to start digest stream');
      }
      setIsRunning(false);
      abortRef.current = null;
    }
  };

  const stopRun = () => {
    abortRef.current?.abort();
  };

  const sortedPapers = useMemo(
    () => [...papers].sort((a, b) => b.relevance_score - a.relevance_score),
    [papers],
  );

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
    <div className="min-h-screen bg-slate-100 text-slate-900">
      <header className="border-b border-slate-200 bg-white">
        <div className="mx-auto flex w-full max-w-7xl items-center justify-between gap-4 px-4 py-4 md:px-6">
          <div>
            <p className="text-xs font-semibold uppercase tracking-wide text-violet-600">Project 12</p>
            <h1 className="text-2xl font-semibold text-slate-900">MCP Research Agent</h1>
            <p className="mt-1 text-sm text-slate-600">
              Same agent, same frontend, same prompt — tools now served via MCP (Model Context Protocol).
            </p>
          </div>
          <a
            href="/"
            className="inline-flex h-fit items-center gap-2 rounded-md bg-slate-800 px-4 py-2 text-sm font-semibold text-white transition-colors hover:bg-slate-700"
          >
            ← Return
          </a>
        </div>
      </header>

      <main className="mx-auto grid w-full max-w-7xl gap-6 px-4 py-6 md:px-6 lg:grid-cols-[360px_minmax(0,1fr)]">
        <section className="rounded-xl border border-slate-200 bg-white p-4 shadow-sm">
          <form className="space-y-4" onSubmit={handleSubmit}>
            <div>
              <label className="mb-2 block text-sm font-medium text-slate-700">Research topic</label>
              <input
                type="text"
                value={topic}
                onChange={(event) => setTopic(event.target.value)}
                placeholder="Example: retrieval augmented generation for enterprise QA"
                className="w-full rounded-md border border-slate-300 px-3 py-2 text-sm outline-none ring-violet-500 focus:ring"
              />
            </div>

            <div>
              <label className="mb-2 block text-sm font-medium text-slate-700">Objective (optional)</label>
              <textarea
                value={objective}
                onChange={(event) => setObjective(event.target.value)}
                placeholder="Example: Focus on production latency, evaluation quality, and deployment patterns."
                className="min-h-28 w-full rounded-md border border-slate-300 px-3 py-2 text-sm outline-none ring-violet-500 focus:ring"
              />
            </div>

            <div className="grid grid-cols-2 gap-3">
              <div>
                <label className="mb-2 block text-xs font-semibold uppercase tracking-wide text-slate-500">Max papers</label>
                <input
                  type="number"
                  min={4}
                  max={40}
                  value={maxPapers}
                  onChange={(event) => setMaxPapers(Number(event.target.value) || 12)}
                  className="w-full rounded-md border border-slate-300 px-3 py-2 text-sm outline-none ring-violet-500 focus:ring"
                />
              </div>
              <div>
                <label className="mb-2 block text-xs font-semibold uppercase tracking-wide text-slate-500">Max batches</label>
                <input
                  type="number"
                  min={1}
                  max={8}
                  value={maxBatches}
                  onChange={(event) => setMaxBatches(Number(event.target.value) || 4)}
                  className="w-full rounded-md border border-slate-300 px-3 py-2 text-sm outline-none ring-violet-500 focus:ring"
                />
              </div>
            </div>

            <div className="flex gap-2">
              <button
                type="submit"
                disabled={isRunning || !topic.trim()}
                className="inline-flex flex-1 items-center justify-center rounded-md bg-violet-600 px-4 py-2 text-sm font-semibold text-white transition-colors hover:bg-violet-700 disabled:cursor-not-allowed disabled:bg-violet-300"
              >
                {isRunning ? 'Running MCP Agent...' : 'Run MCP Research Digest'}
              </button>
              <button
                type="button"
                disabled={!isRunning}
                onClick={stopRun}
                className="inline-flex items-center justify-center rounded-md border border-slate-300 bg-white px-4 py-2 text-sm font-semibold text-slate-700 transition-colors hover:bg-slate-100 disabled:cursor-not-allowed disabled:opacity-60"
              >
                Stop
              </button>
            </div>
          </form>

          {error ? (
            <div className="mt-4 rounded-md border border-red-300 bg-red-50 px-3 py-2 text-sm text-red-700">{error}</div>
          ) : null}

          <div className="mt-4 rounded-lg border border-slate-200 bg-slate-50 p-3">
            <p className="text-xs font-semibold uppercase tracking-wide text-slate-500">Live Progress</p>
            <div className="mt-2 max-h-40 overflow-auto space-y-1 text-sm text-slate-700">
              {progress.length === 0 ? (
                <p className="text-slate-500">Run the agent to see live status updates.</p>
              ) : (
                progress.map((item, index) => (
                  <p key={`${item}-${index}`} className="leading-6">
                    {item}
                  </p>
                ))
              )}
            </div>
          </div>

          <div className="mt-4 rounded-lg border border-violet-100 bg-violet-50 p-3">
            <p className="text-xs font-semibold uppercase tracking-wide text-violet-600">MCP Architecture</p>
            <p className="mt-1 text-xs text-slate-600">
              <code className="rounded bg-violet-100 px-1 py-0.5 font-mono text-violet-800">search_arxiv</code> and{' '}
              <code className="rounded bg-violet-100 px-1 py-0.5 font-mono text-violet-800">score_evidence</code> are served
              by a dedicated MCP stdio server. The agent loop, synthesis prompt, and this UI are identical to Project 10.
            </p>
          </div>
        </section>

        <section className="flex min-h-[60vh] flex-col gap-4">
          <div className="rounded-xl border border-slate-200 bg-white p-4 shadow-sm">
            <p className="text-xs font-semibold uppercase tracking-wide text-slate-500">Evidence Sufficiency</p>
            {evidence ? (
              <div className="mt-3 grid gap-3 md:grid-cols-2 xl:grid-cols-3">
                <div className="rounded-lg border border-slate-200 bg-slate-50 p-3">
                  <p className="text-xs text-slate-500">Papers</p>
                  <p className="text-lg font-semibold text-slate-900">{evidence.papers_collected}</p>
                </div>
                <div className="rounded-lg border border-slate-200 bg-slate-50 p-3">
                  <p className="text-xs text-slate-500">Unique Categories</p>
                  <p className="text-lg font-semibold text-slate-900">{evidence.unique_categories}</p>
                </div>
                <div className="rounded-lg border border-slate-200 bg-slate-50 p-3">
                  <p className="text-xs text-slate-500">Unique Years</p>
                  <p className="text-lg font-semibold text-slate-900">{evidence.unique_years}</p>
                </div>
                <div className="rounded-lg border border-slate-200 bg-slate-50 p-3">
                  <p className="text-xs text-slate-500">Average Relevance</p>
                  <p className="text-lg font-semibold text-slate-900">{evidence.average_relevance.toFixed(3)}</p>
                </div>
                <div className="rounded-lg border border-slate-200 bg-slate-50 p-3">
                  <p className="text-xs text-slate-500">Top Relevance</p>
                  <p className="text-lg font-semibold text-slate-900">{evidence.top_relevance.toFixed(3)}</p>
                </div>
                <div className="rounded-lg border border-slate-200 bg-slate-50 p-3">
                  <p className="text-xs text-slate-500">Status</p>
                  <p className={`text-lg font-semibold ${evidence.sufficient ? 'text-violet-700' : 'text-amber-700'}`}>
                    {evidence.sufficient ? 'Sufficient' : 'Collecting'}
                  </p>
                </div>
              </div>
            ) : (
              <p className="mt-3 text-sm text-slate-600">Evidence metrics will appear while the agent searches arXiv.</p>
            )}

            {evidence?.reason ? <p className="mt-3 text-sm text-slate-700">{evidence.reason}</p> : null}
          </div>

          <div className="rounded-xl border border-slate-200 bg-white p-4 shadow-sm">
            <p className="text-xs font-semibold uppercase tracking-wide text-slate-500">Selected arXiv Evidence</p>
            {sortedPapers.length === 0 ? (
              <p className="mt-3 text-sm text-slate-600">Selected papers will appear here after evidence collection.</p>
            ) : (
              <div className="mt-3 overflow-auto rounded-lg border border-slate-200">
                <table className="min-w-full border-collapse text-left text-sm">
                  <thead className="bg-slate-100 text-slate-700">
                    <tr>
                      <th className="border-b border-slate-200 px-3 py-2 font-semibold">Title</th>
                      <th className="border-b border-slate-200 px-3 py-2 font-semibold">Published</th>
                      <th className="border-b border-slate-200 px-3 py-2 font-semibold">Relevance</th>
                      <th className="border-b border-slate-200 px-3 py-2 font-semibold">Authors</th>
                    </tr>
                  </thead>
                  <tbody>
                    {sortedPapers.map((paper) => (
                      <tr key={paper.arxiv_id} className="odd:bg-white even:bg-slate-50">
                        <td className="border-b border-slate-100 px-3 py-2 align-top text-slate-700">
                          <a href={paper.url} target="_blank" rel="noreferrer" className="font-medium text-violet-700 hover:underline">
                            {paper.title}
                          </a>
                          <p className="mt-1 text-xs text-slate-500">{paper.arxiv_id}</p>
                        </td>
                        <td className="border-b border-slate-100 px-3 py-2 align-top text-slate-700">{formatDate(paper.published)}</td>
                        <td className="border-b border-slate-100 px-3 py-2 align-top text-slate-700">{paper.relevance_score.toFixed(3)}</td>
                        <td className="border-b border-slate-100 px-3 py-2 align-top text-slate-700">{paper.authors.slice(0, 3).join(', ') || '-'}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </div>

          <div className="rounded-xl border border-slate-200 bg-white p-4 shadow-sm">
            <div className="flex items-center justify-between gap-3">
              <p className="text-xs font-semibold uppercase tracking-wide text-slate-500">Structured Digest</p>
              {generatedAt ? <p className="text-xs text-slate-500">Generated: {new Date(generatedAt).toLocaleString()}</p> : null}
            </div>

            {sectionOrder.length === 0 ? (
              <p className="mt-3 text-sm text-slate-600">Digest sections will stream here in real time.</p>
            ) : (
              <div className="mt-3 space-y-3">
                {sectionOrder.map((sectionName) => (
                  <div key={sectionName} className="rounded-lg border border-slate-200 bg-slate-50 p-3">
                    <h3 className="text-sm font-semibold text-slate-900">{sectionName}</h3>
                    <div className="prose prose-sm mt-2 max-w-none text-slate-700">
                      <ReactMarkdown>{sections[sectionName] || ''}</ReactMarkdown>
                    </div>
                  </div>
                ))}
              </div>
            )}
          </div>
        </section>
      </main>
    </div>
  );
}
