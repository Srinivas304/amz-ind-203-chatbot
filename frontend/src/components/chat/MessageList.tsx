import ReactMarkdown from 'react-markdown';
import remarkGfm from 'remark-gfm';
import { containsMarkdownTable, isComparisonPrompt, repairMarkdownTables } from '../../lib/markdown-utils';
import type { AttachmentType, ChatMessage, LocalAttachment } from '../../types';

type MessageListProps = {
  messages: ChatMessage[];
};

const typeIcons: Record<AttachmentType, string> = {
  image: '🖼️',
  video: '🎬',
  table: '📊',
  code: '</>',
  formula: '∑',
  pdf: '📄',
  document: '📎',
};

// Custom table component with enhanced Tailwind styling for better visibility
function Table({ children }: { children: React.ReactNode }) {
  return (
    <div className="mt-3 overflow-x-auto rounded-xl border border-slate-300 bg-white shadow-sm">
      <table className="min-w-full border-collapse text-xs sm:text-sm">
        {children}
      </table>
    </div>
  );
}

function TableHead({ children }: { children: React.ReactNode }) {
  return (
    <thead className="bg-slate-300">
      {children}
    </thead>
  );
}

function TableBody({ children }: { children: React.ReactNode }) {
  return <tbody>{children}</tbody>;
}

function TableRow({ children }: { children: React.ReactNode }) {
  return (
    <tr className="odd:bg-white even:bg-slate-50 hover:bg-slate-100 transition-colors">
      {children}
    </tr>
  );
}

function TableCell({ children, isHeader }: { children: React.ReactNode; isHeader?: boolean }) {
  return isHeader ? (
    <th className="border border-slate-300 px-4 py-3 text-left font-bold text-slate-800 bg-slate-300 whitespace-normal">
      {children}
    </th>
  ) : (
    <td className="border border-slate-300 px-4 py-3 text-slate-700 whitespace-normal">
      {children}
    </td>
  );
}

function AttachmentPreview({ att }: { att: LocalAttachment }) {
  if (att.attachmentType === 'image') {
    return (
      <img
        src={att.previewUrl}
        alt={att.file.name}
        className="mt-2 max-h-48 max-w-full rounded border border-slate-300 object-contain"
      />
    );
  }
  if (att.attachmentType === 'video') {
    return (
      <video
        src={att.previewUrl}
        controls
        className="mt-2 max-h-48 max-w-full rounded border border-slate-300"
      />
    );
  }
  return (
    <div className="mt-2 flex items-center gap-1 rounded-full bg-slate-200 px-2 py-1 text-xs text-slate-700 w-fit">
      <span>{typeIcons[att.attachmentType]}</span>
      <span className="max-w-48 truncate">{att.file.name}</span>
    </div>
  );
}

function LoadingComparisonTable() {
  return (
    <div className="mt-2 rounded-xl border border-slate-200 bg-white p-4 text-slate-700 shadow-sm">
      <div className="flex items-center gap-3">
        <span className="inline-block h-5 w-5 animate-spin rounded-full border-2 border-slate-400 border-r-transparent" />
        <div>
          <div className="font-semibold">Building comparison table</div>
          <div className="text-xs text-slate-500">Formatting the AI response into a structured comparison.</div>
        </div>
      </div>
    </div>
  );
}

function EmptyComparisonFallback() {
  return (
    <div className="mt-2 rounded-xl border border-dashed border-slate-300 bg-white/80 p-4 text-sm text-slate-600 shadow-sm">
      Comparison data is empty. Try asking again with the specific items to compare.
    </div>
  );
}

type ParsedDbTable = {
  sqlLine: string;
  columns: string[];
  rows: string[][];
};

function parseDbSearchTable(content: string): ParsedDbTable | null {
  const lines = content.split('\n').map((line) => line.trimEnd());
  const sqlIndex = lines.findIndex((line) => line.startsWith('Generated SQL:'));
  if (sqlIndex === -1) return null;

  const tableStart = lines.findIndex((line, idx) => idx > sqlIndex && line.trim().startsWith('|'));
  if (tableStart === -1) return null;

  const tableLines: string[] = [];
  for (let i = tableStart; i < lines.length; i++) {
    const line = lines[i].trim();
    if (!line.startsWith('|')) break;
    tableLines.push(line);
  }

  if (tableLines.length < 2) return null;

  const parseRow = (line: string): string[] =>
    line
      .replace(/^\|/, '')
      .replace(/\|$/, '')
      .split('|')
      .map((cell) => cell.trim());

  const columns = parseRow(tableLines[0]);
  if (columns.length === 0) return null;

  const dataLines = tableLines.slice(2);
  const rows = dataLines.map(parseRow).map((row) => {
    const normalized = [...row];
    while (normalized.length < columns.length) normalized.push('');
    return normalized.slice(0, columns.length);
  });

  return {
    sqlLine: lines[sqlIndex],
    columns,
    rows,
  };
}

export function MessageList({ messages }: MessageListProps) {
  return (
    <div className="flex-1 space-y-3 overflow-y-auto rounded-lg border border-slate-200 bg-white p-4">
      {messages.length === 0 ? (
        <p className="text-sm text-slate-500">Start the conversation by sending a message.</p>
      ) : null}

      {messages.map((message, index) => {
        const isUser = message.role === 'user';
        const previousMessage = index > 0 ? messages[index - 1] : undefined;
        const expectsComparisonTable = message.role === 'assistant' && (
          Boolean(message.expectsComparisonTable) ||
          (previousMessage?.role === 'user' && isComparisonPrompt(previousMessage.content))
        );
        const cleanedContent = repairMarkdownTables(message.content || '');
        const parsedDbTable = !isUser ? parseDbSearchTable(cleanedContent) : null;
        const hasTable = containsMarkdownTable(cleanedContent);
        const showComparisonSpinner = expectsComparisonTable && Boolean(message.isStreaming) && !hasTable;
        const showComparisonFallback = expectsComparisonTable && !message.isStreaming && !hasTable;

        return (
          <div
            key={message.id}
            className={`rounded-md p-4 text-sm ${
              isUser
                ? 'ml-auto max-w-[80%] bg-slate-900 text-white'
                : parsedDbTable
                  ? 'mr-auto w-[96%] bg-slate-100 text-slate-900'
                  : 'mr-auto max-w-[80%] bg-slate-100 text-slate-900'
            }`}
          >
            {showComparisonSpinner ? <LoadingComparisonTable /> : null}

            {/* Render DB-search content with explicit table fallback for reliability. */}
            {!showComparisonSpinner && parsedDbTable ? (
              <div className={isUser ? 'text-white' : 'text-slate-900'}>
                <p className="mb-2">{parsedDbTable.sqlLine}</p>
                <Table>
                  <TableHead>
                    <TableRow>
                      {parsedDbTable.columns.map((column) => (
                        <TableCell key={column} isHeader={true}>{column}</TableCell>
                      ))}
                    </TableRow>
                  </TableHead>
                  <TableBody>
                    {parsedDbTable.rows.map((row, rowIndex) => (
                      <TableRow key={`${message.id}-${rowIndex}`}>
                        {row.map((cell, cellIndex) => (
                          <TableCell key={`${message.id}-${rowIndex}-${cellIndex}`}>{cell}</TableCell>
                        ))}
                      </TableRow>
                    ))}
                  </TableBody>
                </Table>
              </div>
            ) : null}

            {/* Render markdown content including tables */}
            {!showComparisonSpinner && !parsedDbTable && cleanedContent.trim().length > 0 ? (
            <div className={isUser ? 'text-white' : 'text-slate-900'}>
              <ReactMarkdown
                remarkPlugins={[remarkGfm]}
                components={{
                  table: Table as any,
                  thead: TableHead as any,
                  tbody: TableBody as any,
                  tr: TableRow as any,
                  th: ({ children }) => <TableCell isHeader={true}>{children}</TableCell>,
                  td: ({ children }) => <TableCell isHeader={false}>{children}</TableCell>,
                  code: ({ children, className }) =>
                    className ? (
                      <pre className="mt-2 overflow-x-auto rounded bg-slate-900 p-2 text-slate-100">
                        <code className={`font-mono text-xs ${className}`}>{children}</code>
                      </pre>
                    ) : (
                      <code className="rounded bg-slate-200 px-1.5 py-0.5 font-mono text-xs">
                        {children}
                      </code>
                    ),
                  blockquote: ({ children }) => (
                    <blockquote className="mt-2 border-l-4 border-slate-400 pl-3 italic text-slate-600">
                      {children}
                    </blockquote>
                  ),
                  h1: ({ children }) => <h1 className="mt-3 text-lg font-bold">{children}</h1>,
                  h2: ({ children }) => <h2 className="mt-2 text-base font-bold">{children}</h2>,
                  h3: ({ children }) => <h3 className="mt-2 text-sm font-bold">{children}</h3>,
                  ul: ({ children }) => <ul className="mt-1 list-inside list-disc space-y-1 ml-2">{children}</ul>,
                  ol: ({ children }) => <ol className="mt-1 list-inside list-decimal space-y-1 ml-2">{children}</ol>,
                  li: ({ children }) => <li>{children}</li>,
                  a: ({ href, children }) => (
                    <a href={href} target="_blank" rel="noopener noreferrer" className="text-blue-500 underline">
                      {children}
                    </a>
                  ),
                  img: ({ src, alt }) => (
                    <img
                      src={src || ''}
                      alt={alt || 'Generated image'}
                      className="mt-2 max-h-112 w-full rounded-lg border border-slate-300 bg-white object-contain"
                      loading="lazy"
                    />
                  ),
                  p: ({ children }) => {
                    const content = String(children);
                    if (content.includes('|')) {
                      return <>{children}</>;
                    }
                    return <p className="mb-2">{children}</p>;
                  },
                }}
              >
                {cleanedContent}
              </ReactMarkdown>
            </div>
            ) : null}

            {showComparisonFallback ? <EmptyComparisonFallback /> : null}

            {/* Render attachment previews for user messages */}
            {message.attachments && message.attachments.length > 0 && (
              <div className="mt-2 flex flex-col gap-1">
                {message.attachments.map((att) => (
                  <AttachmentPreview key={att.localId} att={att} />
                ))}
              </div>
            )}
          </div>
        );
      })}
    </div>
  );
}

