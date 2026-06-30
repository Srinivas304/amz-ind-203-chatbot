import { useMemo, useState } from 'react';
import { useMutation } from '@tanstack/react-query';

import { runDbSearch } from '../../lib/api';
import type { DbSearchResponse, DbSearchRow } from '../../types';

const PAGE_SIZE = 10;

type SortDirection = 'asc' | 'desc';

function formatCellValue(value: unknown): string {
  if (value === null || value === undefined) return '';
  if (typeof value === 'object') return JSON.stringify(value);
  return String(value);
}

function compareValues(a: unknown, b: unknown, direction: SortDirection): number {
  const multiplier = direction === 'asc' ? 1 : -1;

  if (typeof a === 'number' && typeof b === 'number') {
    return (a - b) * multiplier;
  }

  const aText = formatCellValue(a).toLowerCase();
  const bText = formatCellValue(b).toLowerCase();
  return aText.localeCompare(bText) * multiplier;
}

export function DbSearchPanel() {
  const [query, setQuery] = useState('');
  const [result, setResult] = useState<DbSearchResponse | null>(null);
  const [filterText, setFilterText] = useState('');
  const [sortColumn, setSortColumn] = useState<string | null>(null);
  const [sortDirection, setSortDirection] = useState<SortDirection>('asc');
  const [page, setPage] = useState(1);

  const searchMutation = useMutation({
    mutationFn: (nlQuery: string) => runDbSearch(nlQuery),
    onSuccess: (response) => {
      setResult(response);
      setFilterText('');
      setSortColumn(null);
      setSortDirection('asc');
      setPage(1);
    },
  });

  const rows = useMemo<DbSearchRow[]>(() => {
    if (!result || result.queryType !== 'table' || !Array.isArray(result.data)) {
      return [];
    }
    return result.data;
  }, [result]);

  const columns = useMemo<string[]>(() => {
    const found = new Set<string>();
    rows.forEach((row) => {
      Object.keys(row).forEach((key) => found.add(key));
    });
    return Array.from(found);
  }, [rows]);

  const filteredRows = useMemo(() => {
    const text = filterText.trim().toLowerCase();
    if (!text) return rows;

    return rows.filter((row) =>
      columns.some((column) => formatCellValue(row[column]).toLowerCase().includes(text)),
    );
  }, [rows, columns, filterText]);

  const sortedRows = useMemo(() => {
    if (!sortColumn) return filteredRows;

    return [...filteredRows].sort((a, b) =>
      compareValues(a[sortColumn], b[sortColumn], sortDirection),
    );
  }, [filteredRows, sortColumn, sortDirection]);

  const totalPages = Math.max(1, Math.ceil(sortedRows.length / PAGE_SIZE));
  const pageSafe = Math.min(page, totalPages);
  const pageRows = useMemo(() => {
    const start = (pageSafe - 1) * PAGE_SIZE;
    return sortedRows.slice(start, start + PAGE_SIZE);
  }, [sortedRows, pageSafe]);

  const handleRunSearch = () => {
    const trimmed = query.trim();
    if (!trimmed || searchMutation.isPending) return;
    searchMutation.mutate(trimmed);
  };

  const toggleSort = (column: string) => {
    if (sortColumn === column) {
      setSortDirection((prev) => (prev === 'asc' ? 'desc' : 'asc'));
      return;
    }
    setSortColumn(column);
    setSortDirection('asc');
  };

  const countValue =
    result && result.queryType === 'count' && !Array.isArray(result.data)
      ? result.data.count
      : null;

  return (
    <section className="mx-auto flex h-[80vh] w-full max-w-6xl flex-col rounded-xl bg-slate-50 p-4 shadow-sm">
      <div className="mb-3 flex items-center justify-between">
        <h2 className="text-lg font-semibold text-slate-900">Database Search</h2>
        <span className="text-xs text-slate-500">Natural language to SQL</span>
      </div>

      <div className="rounded-lg border border-slate-200 bg-white p-3">
        <label className="mb-2 block text-sm font-medium text-slate-700">Ask a database question</label>
        <div className="flex flex-col gap-2 md:flex-row">
          <textarea
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            placeholder="Example: Show list of users"
            className="min-h-18 flex-1 rounded-md border border-slate-300 px-3 py-2 text-sm outline-none ring-blue-500 focus:ring"
          />
          <button
            type="button"
            onClick={handleRunSearch}
            disabled={searchMutation.isPending || !query.trim()}
            className="h-fit rounded-md bg-blue-600 px-4 py-2 text-sm font-semibold text-white hover:bg-blue-700 disabled:cursor-not-allowed disabled:bg-blue-300"
          >
            {searchMutation.isPending ? 'Searching...' : 'DB Serach'}
          </button>
        </div>
      </div>

      {searchMutation.error && (
        <div className="mt-3 rounded-md border border-red-300 bg-red-50 px-3 py-2 text-sm text-red-700">
          {searchMutation.error instanceof Error ? searchMutation.error.message : 'Failed to run database search'}
        </div>
      )}

      {result && (
        <div className="mt-4 flex min-h-0 flex-1 flex-col gap-3">
          <div className="rounded-md border border-slate-200 bg-white px-3 py-2">
            <p className="text-xs font-semibold uppercase tracking-wide text-slate-500">Generated SQL</p>
            <pre className="mt-1 overflow-x-auto whitespace-pre-wrap text-xs text-slate-700">{result.generatedSql}</pre>
          </div>

          {countValue !== null ? (
            <div className="rounded-lg border border-emerald-300 bg-emerald-50 p-4">
              <p className="text-sm font-semibold text-emerald-800">Count Result</p>
              <p className="mt-1 text-3xl font-bold text-emerald-900">{String(countValue)}</p>
            </div>
          ) : (
            <div className="flex min-h-0 flex-1 flex-col rounded-lg border border-slate-200 bg-white p-3">
              <div className="mb-3 flex flex-col gap-2 md:flex-row md:items-center md:justify-between">
                <p className="text-sm text-slate-600">
                  Rows: <span className="font-semibold">{sortedRows.length}</span>
                </p>
                <input
                  value={filterText}
                  onChange={(e) => {
                    setFilterText(e.target.value);
                    setPage(1);
                  }}
                  placeholder="Filter results"
                  className="w-full rounded-md border border-slate-300 px-3 py-1.5 text-sm outline-none ring-blue-500 focus:ring md:w-72"
                />
              </div>

              <div className="min-h-0 flex-1 overflow-auto rounded-md border border-slate-200">
                <table className="min-w-full border-collapse text-left text-sm">
                  <thead className="sticky top-0 bg-slate-100 text-slate-700">
                    <tr>
                      {columns.map((column) => (
                        <th key={column} className="border-b border-slate-200 px-3 py-2 font-semibold">
                          <button
                            type="button"
                            onClick={() => toggleSort(column)}
                            className="inline-flex items-center gap-1 hover:text-blue-700"
                          >
                            {column}
                            {sortColumn === column ? (sortDirection === 'asc' ? '↑' : '↓') : ''}
                          </button>
                        </th>
                      ))}
                    </tr>
                  </thead>
                  <tbody>
                    {pageRows.length === 0 ? (
                      <tr>
                        <td className="px-3 py-4 text-center text-slate-500" colSpan={Math.max(columns.length, 1)}>
                          No rows found
                        </td>
                      </tr>
                    ) : (
                      pageRows.map((row, rowIndex) => (
                        <tr key={rowIndex} className="odd:bg-white even:bg-slate-50">
                          {columns.map((column) => (
                            <td key={column} className="border-b border-slate-100 px-3 py-2 align-top text-slate-700">
                              {formatCellValue(row[column])}
                            </td>
                          ))}
                        </tr>
                      ))
                    )}
                  </tbody>
                </table>
              </div>

              {/* Always show the raw database response for debugging and clarity */}
              <div className="mt-4 rounded-md border border-slate-200 bg-slate-50 p-2">
                <p className="text-xs font-semibold uppercase tracking-wide text-slate-500 mb-1">Raw Database Response</p>
                <pre className="overflow-x-auto whitespace-pre-wrap text-xs text-slate-700">{JSON.stringify(result.data, null, 2)}</pre>
              </div>
            </div>
          )}
        </div>
      )}
    </section>
  );
}
