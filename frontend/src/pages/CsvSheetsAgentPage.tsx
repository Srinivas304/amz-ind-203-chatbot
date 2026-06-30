import { useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';

import { Login } from '../components/auth/Login';
import { getCurrentUser, runSheetQuery } from '../lib/api';
import type { SheetQueryResponse, SheetQuerySourceType, User } from '../types';

function formatCellValue(value: unknown): string {
  if (value === null || value === undefined) return '';
  if (typeof value === 'object') return JSON.stringify(value);
  return String(value);
}

export function CsvSheetsAgentPage() {
  const queryClient = useQueryClient();
  const [currentUser, setCurrentUser] = useState<User | null>(null);
  const [sourceType, setSourceType] = useState<SheetQuerySourceType>('upload');
  const [question, setQuestion] = useState('');
  const [googleSheetReference, setGoogleSheetReference] = useState('');
  const [worksheetName, setWorksheetName] = useState('');
  const [selectedFile, setSelectedFile] = useState<File | null>(null);
  const [result, setResult] = useState<SheetQueryResponse | null>(null);

  const { data: currentUserData, isLoading: isLoadingCurrentUser } = useQuery({
    queryKey: ['current-user'],
    queryFn: getCurrentUser,
    retry: false,
    refetchOnWindowFocus: false,
  });

  const activeUser = currentUser ?? currentUserData ?? null;

  const queryMutation = useMutation({
    mutationFn: () =>
      runSheetQuery({
        question: question.trim(),
        sourceType,
        file: selectedFile,
        googleSheetReference: googleSheetReference.trim(),
        worksheetName: worksheetName.trim(),
      }),
    onSuccess: (response) => {
      setResult(response);
    },
  });

  const handleLogin = (user: User) => {
    setCurrentUser(user);
    queryClient.setQueryData(['current-user'], user);
  };

  const handleSubmit = (event: React.FormEvent) => {
    event.preventDefault();
    if (queryMutation.isPending) return;
    queryMutation.mutate();
  };

  // Derive table headers from the actual projected rows, not the full column list.
  // This ensures only the columns present in the query result are displayed.
  const tableColumns: string[] =
    result && result.previewRows.length > 0
      ? Object.keys(result.previewRows[0])
      : [];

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
            <p className="text-xs font-semibold uppercase tracking-wide text-blue-600">Query Agent</p>
            <h1 className="text-2xl font-semibold text-slate-900">CSV / Google Sheets Query Agent</h1>
            <p className="mt-1 text-sm text-slate-600">
              Load a CSV, XLSX, or Google Sheet and ask natural-language questions over the dataframe.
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
          <div className="mb-4 flex rounded-lg bg-slate-100 p-1">
            <button
              type="button"
              onClick={() => setSourceType('upload')}
              className={`flex-1 rounded-md px-3 py-2 text-sm font-semibold transition-colors ${
                sourceType === 'upload' ? 'bg-blue-600 text-white' : 'text-slate-700 hover:bg-slate-200'
              }`}
            >
              CSV / XLSX Upload
            </button>
            <button
              type="button"
              onClick={() => setSourceType('google_sheet')}
              className={`flex-1 rounded-md px-3 py-2 text-sm font-semibold transition-colors ${
                sourceType === 'google_sheet' ? 'bg-blue-600 text-white' : 'text-slate-700 hover:bg-slate-200'
              }`}
            >
              Google Sheet
            </button>
          </div>

          <form className="space-y-4" onSubmit={handleSubmit}>
            {sourceType === 'upload' ? (
              <div>
                <label className="mb-2 block text-sm font-medium text-slate-700">Select CSV or XLSX file</label>
                <input
                  type="file"
                  accept=".csv,.xlsx"
                  onChange={(event) => setSelectedFile(event.target.files?.[0] ?? null)}
                  className="block w-full rounded-md border border-slate-300 bg-white px-3 py-2 text-sm text-slate-700 file:mr-3 file:rounded-md file:border-0 file:bg-slate-800 file:px-3 file:py-2 file:text-sm file:font-semibold file:text-white hover:file:bg-slate-700"
                />
                {selectedFile ? <p className="mt-2 text-xs text-slate-500">Selected: {selectedFile.name}</p> : null}
              </div>
            ) : (
              <div>
                <label className="mb-2 block text-sm font-medium text-slate-700">Google Sheet URL or ID (optional override)</label>
                <input
                  type="text"
                  value={googleSheetReference}
                  onChange={(event) => setGoogleSheetReference(event.target.value)}
                  placeholder="Leave empty to use GOOGLE_SHEET_ID from .env"
                  className="w-full rounded-md border border-slate-300 px-3 py-2 text-sm outline-none ring-blue-500 focus:ring"
                />
                <p className="mt-2 text-xs text-slate-500">
                  If this is empty, backend uses GOOGLE_SHEET_ID from .env. The service account must have access to that sheet.
                </p>
              </div>
            )}

            <div>
              <label className="mb-2 block text-sm font-medium text-slate-700">Worksheet name (optional)</label>
              <input
                type="text"
                value={worksheetName}
                onChange={(event) => setWorksheetName(event.target.value)}
                placeholder="Leave blank to use the first worksheet"
                className="w-full rounded-md border border-slate-300 px-3 py-2 text-sm outline-none ring-blue-500 focus:ring"
              />
            </div>

            <div>
              <label className="mb-2 block text-sm font-medium text-slate-700">Ask a question</label>
              <textarea
                value={question}
                onChange={(event) => setQuestion(event.target.value)}
                placeholder="Example: Which customer has the highest total sales?"
                className="min-h-32 w-full rounded-md border border-slate-300 px-3 py-2 text-sm outline-none ring-blue-500 focus:ring"
              />
            </div>

            <button
              type="submit"
              disabled={
                queryMutation.isPending ||
                !question.trim() ||
                (sourceType === 'upload' ? !selectedFile : false)
              }
              className="inline-flex w-full items-center justify-center rounded-md bg-blue-600 px-4 py-2 text-sm font-semibold text-white transition-colors hover:bg-blue-700 disabled:cursor-not-allowed disabled:bg-blue-300"
            >
              {queryMutation.isPending ? 'Analyzing...' : 'Run Query Agent'}
            </button>
          </form>

          {queryMutation.error ? (
            <div className="mt-4 rounded-md border border-red-300 bg-red-50 px-3 py-2 text-sm text-red-700">
              {queryMutation.error instanceof Error ? queryMutation.error.message : 'Failed to analyze spreadsheet data'}
            </div>
          ) : null}
        </section>

        <section className="flex min-h-[60vh] flex-col gap-4">
          <div className="rounded-xl border border-slate-200 bg-white p-4 shadow-sm">
            <div className="flex flex-col gap-2 md:flex-row md:items-start md:justify-between">
              <div>
                <p className="text-xs font-semibold uppercase tracking-wide text-slate-500">Agent Answer</p>
                <h2 className="mt-1 text-lg font-semibold text-slate-900">Result</h2>
              </div>
              {result ? (
                <div className="rounded-lg bg-slate-100 px-3 py-2 text-sm text-slate-600">
                  <span className="font-semibold text-slate-900">{result.rowCount}</span> rows across{' '}
                  <span className="font-semibold text-slate-900">{result.columnCount}</span> columns
                </div>
              ) : null}
            </div>

            {queryMutation.isPending ? (
              <div className="mt-4 rounded-lg border border-dashed border-slate-300 bg-slate-50 p-6 text-sm text-slate-600">
                Loading dataframe, invoking the agent, and preparing a preview...
              </div>
            ) : result ? (
              <div className="mt-4 space-y-4">
                <div className="rounded-lg border border-blue-200 bg-blue-50 p-4">
                  <p className="text-sm leading-6 text-slate-800">{result.answer}</p>
                </div>

                <div className="grid gap-3 md:grid-cols-2 xl:grid-cols-4">
                  <div className="rounded-lg border border-slate-200 bg-slate-50 p-3">
                    <p className="text-xs font-semibold uppercase tracking-wide text-slate-500">Source</p>
                    <p className="mt-1 text-sm font-medium text-slate-900">{result.sourceName}</p>
                  </div>
                  <div className="rounded-lg border border-slate-200 bg-slate-50 p-3">
                    <p className="text-xs font-semibold uppercase tracking-wide text-slate-500">Type</p>
                    <p className="mt-1 text-sm font-medium capitalize text-slate-900">
                      {result.sourceType === 'google_sheet' ? 'Google Sheet' : 'Upload'}
                    </p>
                  </div>
                  <div className="rounded-lg border border-slate-200 bg-slate-50 p-3">
                    <p className="text-xs font-semibold uppercase tracking-wide text-slate-500">Worksheet</p>
                    <p className="mt-1 text-sm font-medium text-slate-900">{result.worksheetName || 'Primary sheet'}</p>
                  </div>
                  <div className="rounded-lg border border-slate-200 bg-slate-50 p-3">
                    <p className="text-xs font-semibold uppercase tracking-wide text-slate-500">Columns</p>
                    <p className="mt-1 text-sm font-medium text-slate-900">{result.columns.join(', ') || 'No columns'}</p>
                  </div>
                </div>
              </div>
            ) : (
              <div className="mt-4 rounded-lg border border-dashed border-slate-300 bg-slate-50 p-6 text-sm text-slate-600">
                Choose a source, ask a question, and the agent will answer from the uploaded dataframe or Google Sheet.
              </div>
            )}
          </div>

          <div className="rounded-xl border border-slate-200 bg-white p-4 shadow-sm">
            <p className="text-xs font-semibold uppercase tracking-wide text-slate-500">Query Result Rows</p>
            {result ? (
              <div className="mt-3 overflow-auto rounded-lg border border-slate-200">
                <table className="min-w-full border-collapse text-left text-sm">
                  <thead className="bg-slate-100 text-slate-700">
                    <tr>
                      {tableColumns.map((column) => (
                        <th key={column} className="border-b border-slate-200 px-3 py-2 font-semibold">
                          {column}
                        </th>
                      ))}
                    </tr>
                  </thead>
                  <tbody>
                    {result.previewRows.length === 0 ? (
                      <tr>
                        <td className="px-3 py-4 text-center text-slate-500" colSpan={Math.max(result.columnCount, 1)}>
                          No matching rows found for the current query
                        </td>
                      </tr>
                    ) : (
                      result.previewRows.map((row, rowIndex) => (
                        <tr key={`${result.sourceName}-${rowIndex}`} className="odd:bg-white even:bg-slate-50">
                          {tableColumns.map((column) => (
                            <td key={`${rowIndex}-${column}`} className="border-b border-slate-100 px-3 py-2 align-top text-slate-700">
                              {formatCellValue(row[column])}
                            </td>
                          ))}
                        </tr>
                      ))
                    )}
                  </tbody>
                </table>
              </div>
            ) : (
              <p className="mt-3 text-sm text-slate-600">Matching rows will appear here after a successful query.</p>
            )}
          </div>

          <div className="rounded-xl border border-slate-200 bg-white p-4 shadow-sm">
            <p className="text-xs font-semibold uppercase tracking-wide text-slate-500">Agent Steps</p>
            {result && result.intermediateSteps.length > 0 ? (
              <div className="mt-3 space-y-2">
                {result.intermediateSteps.map((step, index) => (
                  <div key={`${step}-${index}`} className="rounded-lg border border-slate-200 bg-slate-50 px-3 py-2 text-sm text-slate-700">
                    {step}
                  </div>
                ))}
              </div>
            ) : (
              <p className="mt-3 text-sm text-slate-600">Intermediate reasoning steps will appear here when provided by the agent.</p>
            )}
          </div>
        </section>
      </main>
    </div>
  );
}
