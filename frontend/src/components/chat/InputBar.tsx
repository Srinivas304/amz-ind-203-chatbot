import { useRef, useState, type FormEvent, type KeyboardEvent, useEffect } from 'react';
import type { AttachmentType, ChatResponseMode, LocalAttachment } from '../../types';

type InputBarProps = {
  isSending: boolean;
  onSend: (message: string, attachments: LocalAttachment[], responseMode: ChatResponseMode) => void;
};

// Accepted file types per picker button
const ACCEPT: Record<string, string> = {
  image: 'image/jpeg,image/png,image/gif,image/webp,image/svg+xml,image/heic,image/heif,.heic,.heif',
  video: 'video/mp4,video/webm,video/quicktime,video/x-matroska,video/x-msvideo,video/avi,video/m4v,.mkv,.avi,.m4v',
  table: '.csv,.xlsx,.xls',
  code: '.py,.js,.ts,.jsx,.tsx,.java,.c,.cpp,.go,.rs,.sh,.rb,.php,.cs,.json,.html,.css,.txt',
  formula: '.tex,.latex',
  pdf: '.pdf,application/pdf',
};

// File type configuration with icons and colors
const FILE_TYPE_CONFIG: Record<AttachmentType, { icon: string; bgColor: string; label: string }> = {
  image: { icon: '🖼️', bgColor: 'bg-gradient-to-br from-purple-500 to-pink-500', label: 'Image' },
  video: { icon: '🎬', bgColor: 'bg-gradient-to-br from-blue-500 to-cyan-500', label: 'Video' },
  table: { icon: '📊', bgColor: 'bg-gradient-to-br from-emerald-500 to-teal-500', label: 'Table' },
  code: { icon: '</>', bgColor: 'bg-gradient-to-br from-orange-500 to-red-500', label: 'Code' },
  formula: { icon: '∑', bgColor: 'bg-gradient-to-br from-pink-500 to-rose-500', label: 'Formula' },
  pdf: { icon: '📄', bgColor: 'bg-gradient-to-br from-red-500 to-orange-500', label: 'PDF' },
  document: { icon: '📎', bgColor: 'bg-gradient-to-br from-slate-500 to-gray-500', label: 'Document' },
};

// Blocked file extensions for security
const BLOCKED_EXTENSIONS = new Set([
  '.exe', '.bat', '.cmd', '.com', '.pif', '.scr', '.vbs', '.vbe',
  '.dll', '.sys', '.drv', '.cpl',
  '.msi', '.msp',
  '.app', '.deb', '.rpm', '.dmg',
  '.ps1', '.psc1', '.psc2',
]);

function isBlockedExtension(filename: string): boolean {
  const ext = filename.substring(filename.lastIndexOf('.')).toLowerCase();
  return BLOCKED_EXTENSIONS.has(ext);
}

let _localIdCounter = 0;
function nextLocalId() {
  _localIdCounter += 1;
  return `local-${_localIdCounter}`;
}

function getFileSizeLabel(bytes: number): string {
  if (bytes < 1024) return `${bytes}B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)}KB`;
  return `${(bytes / (1024 * 1024)).toFixed(1)}MB`;
}

function mimeToType(file: File): AttachmentType {
  const mime = file.type;
  if (mime.startsWith('image/')) return 'image';
  if (mime.startsWith('video/')) return 'video';
  if (mime === 'application/pdf') return 'pdf';
  if (mime === 'text/csv' || mime.includes('spreadsheet') || mime.includes('excel')) return 'table';
  const ext = file.name.split('.').pop()?.toLowerCase() ?? '';
  if (['tex', 'latex'].includes(ext)) return 'formula';
  if (['py', 'js', 'ts', 'jsx', 'tsx', 'java', 'c', 'cpp', 'go', 'rs', 'sh', 'rb', 'php', 'cs', 'json', 'html', 'css'].includes(ext)) return 'code';
  return 'document';
}

/**
 * Modern attachment preview card with gradient background and smooth interactions
 */
function AttachmentCard({ att, onRemove }: { att: LocalAttachment; onRemove: () => void }) {
  const config = FILE_TYPE_CONFIG[att.attachmentType];
  const sizeLabel = getFileSizeLabel(att.file.size);

  // Image preview with thumbnail
  if (att.attachmentType === 'image') {
    return (
      <div className="relative group">
        <div className="relative h-24 w-24 rounded-lg overflow-hidden shadow-lg hover:shadow-xl transition-shadow duration-200">
          <img 
            src={att.previewUrl} 
            alt={att.file.name} 
            className="h-full w-full object-cover" 
          />
          <div className="absolute inset-0 bg-black/0 group-hover:bg-black/20 transition-colors duration-200" />
        </div>
        <button
          type="button"
          onClick={onRemove}
          className="absolute -top-2 -right-2 h-5 w-5 rounded-full bg-red-500 text-white shadow-md hover:bg-red-600 flex items-center justify-center text-xs font-bold transition-colors"
        >
          ✕
        </button>
        <div className="mt-1 text-xs text-slate-600 text-center truncate px-1">{att.file.name}</div>
      </div>
    );
  }

  // Video preview with play icon
  if (att.attachmentType === 'video') {
    return (
      <div className="relative group">
        <div className="relative h-24 w-24 rounded-lg overflow-hidden shadow-lg hover:shadow-xl transition-shadow bg-slate-900">
          <video src={att.previewUrl} className="h-full w-full object-cover" muted />
          <div className="absolute inset-0 flex items-center justify-center">
            <div className="h-8 w-8 rounded-full bg-white/30 backdrop-blur-sm flex items-center justify-center group-hover:bg-white/50 transition-colors">
              <span className="text-white">▶</span>
            </div>
          </div>
        </div>
        <button
          type="button"
          onClick={onRemove}
          className="absolute -top-2 -right-2 h-5 w-5 rounded-full bg-red-500 text-white shadow-md hover:bg-red-600 flex items-center justify-center text-xs font-bold transition-colors"
        >
          ✕
        </button>
        <div className="mt-1 text-xs text-slate-600 text-center truncate px-1">{att.file.name}</div>
      </div>
    );
  }

  // Generic file card with gradient background
  return (
    <div className="relative group">
      <div className={`h-24 w-24 rounded-lg shadow-lg hover:shadow-xl transition-all duration-200 ${config.bgColor} p-3 flex flex-col items-center justify-center text-white group-hover:scale-105`}>
        <div className="text-2xl mb-1">{config.icon}</div>
        <div className="text-xs font-semibold text-center leading-tight line-clamp-1">{config.label}</div>
      </div>
      <button
        type="button"
        onClick={onRemove}
        className="absolute -top-2 -right-2 h-5 w-5 rounded-full bg-red-500 text-white shadow-md hover:bg-red-600 flex items-center justify-center text-xs font-bold transition-colors"
      >
        ✕
      </button>
      <div className="mt-1 text-xs text-slate-600 text-center truncate px-1" title={att.file.name}>
        {att.file.name.substring(0, 12)}
        {att.file.name.length > 12 ? '...' : ''}
      </div>
      <div className="mt-0.5 text-xs text-slate-500 text-center">{sizeLabel}</div>
    </div>
  );
}

/**
 * Modern attachment toolbar with drag-and-drop support
 */
function AttachmentToolbar({ fileInputRefs, onAddFiles }: { 
  fileInputRefs: React.MutableRefObject<Record<string, HTMLInputElement | null>>;
  onAddFiles: (files: FileList | null, type?: string) => void;
}) {
  const [isDragging, setIsDragging] = useState(false);
  const dragZoneRef = useRef<HTMLDivElement>(null);

  const handleDragEnter = (e: React.DragEvent) => {
    e.preventDefault();
    e.stopPropagation();
    setIsDragging(true);
  };

  const handleDragLeave = (e: React.DragEvent) => {
    e.preventDefault();
    e.stopPropagation();
    if (e.currentTarget === dragZoneRef.current) {
      setIsDragging(false);
    }
  };

  const handleDrop = (e: React.DragEvent) => {
    e.preventDefault();
    e.stopPropagation();
    setIsDragging(false);
    if (e.dataTransfer.files) {
      onAddFiles(e.dataTransfer.files);
    }
  };

  const toolbarButtons: { key: keyof typeof ACCEPT; label: string; icon: string; title: string }[] = [
    { key: 'image', label: 'Image', icon: '🖼️', title: 'Attach image' },
    { key: 'video', label: 'Video', icon: '🎬', title: 'Attach video' },
    { key: 'table', label: 'Table', icon: '📊', title: 'Attach table (CSV / Excel)' },
    { key: 'code', label: 'Code', icon: '</>', title: 'Attach code file' },
    { key: 'formula', label: 'Formula', icon: '∑', title: 'Attach formula (LaTeX)' },
     { key: 'pdf', label: 'PDF', icon: '📄', title: 'Attach PDF' },
  ];

  return (
    <div
      ref={dragZoneRef}
      onDragEnter={handleDragEnter}
      onDragLeave={handleDragLeave}
      onDrop={handleDrop}
      className={`transition-all duration-200 rounded-lg border-2 p-2 ${
        isDragging 
          ? 'border-blue-400 bg-blue-50/50 backdrop-blur-sm' 
          : 'border-slate-200 bg-slate-50/50'
      }`}
    >
      <div className="flex items-center gap-1 flex-wrap">
        {toolbarButtons.map(({ key, icon, title }) => (
          <button
            key={key}
            type="button"
            title={title}
            onClick={() => fileInputRefs.current[key]?.click()}
            className="rounded-md px-2.5 py-1.5 text-sm font-medium text-slate-600 hover:text-slate-900 hover:bg-white transition-all duration-150 active:scale-95 flex items-center gap-1"
          >
            <span className="text-base">{icon}</span>
            <span className="hidden sm:inline text-xs">{key === 'table' ? 'Table' : key === 'code' ? 'Code' : key === 'formula' ? 'Formula' : 'Add'}</span>
          </button>
        ))}

        {/* Hidden file inputs */}
        {toolbarButtons.map(({ key }) => (
          <input
            key={key}
            type="file"
            multiple
            accept={ACCEPT[key]}
            className="hidden"
            ref={(el) => { fileInputRefs.current[key] = el; }}
            onChange={(e) => { onAddFiles(e.target.files, key); e.target.value = ''; }}
          />
        ))}

        {isDragging && (
          <div className="ml-2 text-xs text-blue-600 font-medium">Drop files here</div>
        )}
      </div>
    </div>
  );
}

export function InputBar({ isSending, onSend }: InputBarProps) {
  const [value, setValue] = useState('');
  const [attachments, setAttachments] = useState<LocalAttachment[]>([]);
  const [showAttachmentUI, setShowAttachmentUI] = useState(false);
  const [responseMode, setResponseMode] = useState<ChatResponseMode>('llm_content');
  const textareaRef = useRef<HTMLTextAreaElement>(null);
  const fileInputRefs = useRef<Record<string, HTMLInputElement | null>>({});

  // Auto-resize textarea
  useEffect(() => {
    const ta = textareaRef.current;
    if (!ta) return;
    ta.style.height = 'auto';
    ta.style.height = `${Math.min(ta.scrollHeight, 200)}px`;
  }, [value]);

  function addFiles(files: FileList | null, type?: string) {
    if (!files) return;
    const blockedFiles: string[] = [];
    const validFiles: File[] = [];

    Array.from(files).forEach((file) => {
      if (isBlockedExtension(file.name)) {
        blockedFiles.push(file.name);
      } else {
        validFiles.push(file);
      }
    });

    if (blockedFiles.length > 0) {
      alert(`Cannot upload file(s): ${blockedFiles.join(', ')}\n\nExecutable files are not allowed for security reasons.`);
    }

    if (validFiles.length === 0) return;

    const newAtts: LocalAttachment[] = validFiles.map((file) => ({
      localId: nextLocalId(),
      file,
      attachmentType: type ? (type as AttachmentType) : mimeToType(file),
      previewUrl: URL.createObjectURL(file),
    }));
    setAttachments((prev) => [...prev, ...newAtts]);
  }

  function removeAttachment(localId: string) {
    setAttachments((prev) => {
      const removed = prev.find((a) => a.localId === localId);
      if (removed) URL.revokeObjectURL(removed.previewUrl);
      return prev.filter((a) => a.localId !== localId);
    });
  }

  function handleSubmit(event?: FormEvent<HTMLFormElement>) {
    event?.preventDefault();
    const trimmed = value.trim();
    if ((!trimmed && attachments.length === 0) || isSending) return;
    onSend(trimmed, attachments, responseMode);
    setValue('');
    setAttachments([]);
    setShowAttachmentUI(false);
  }

  function handleKeyDown(e: KeyboardEvent<HTMLTextAreaElement>) {
    if (e.key === 'Enter' && !e.shiftKey) {
      e.preventDefault();
      handleSubmit();
    }
  }

  function handleCreateImage() {
    const trimmed = value.trim();
    if (!trimmed || isSending) return;
    
    // Prepend image generation intent to trigger backend image gen
    const imagePrompt = `Create image of: ${trimmed}`;
    onSend(imagePrompt, [], responseMode);
    setValue('');
    setAttachments([]);
    setShowAttachmentUI(false);
  }

  return (
    <form className="mt-4 flex flex-col gap-3" onSubmit={handleSubmit}>
      {/* Response mode selector */}
      <div className="flex items-center justify-between rounded-lg border border-slate-200 bg-white px-3 py-2">
        <p className="text-xs font-semibold uppercase tracking-wider text-slate-600">Response Mode</p>
        <div className="inline-flex rounded-lg border border-slate-300 bg-slate-100 p-1">
          <button
            type="button"
            onClick={() => setResponseMode('rag_context')}
            className={`rounded-md px-3 py-1.5 text-xs font-semibold transition-colors ${
              responseMode === 'rag_context'
                ? 'bg-blue-600 text-white shadow-sm'
                : 'text-slate-700 hover:bg-slate-200'
            }`}
            title="Use retrieved document context only"
            disabled={isSending}
          >
            RAG
          </button>
          <button
            type="button"
            onClick={() => setResponseMode('llm_content')}
            className={`rounded-md px-3 py-1.5 text-xs font-semibold transition-colors ${
              responseMode === 'llm_content'
                ? 'bg-blue-600 text-white shadow-sm'
                : 'text-slate-700 hover:bg-slate-200'
            }`}
            title="Use general LLM knowledge"
            disabled={isSending}
          >
            LLM
          </button>
        </div>
      </div>

      {/* Attachment previews grid */}
      {attachments.length > 0 && (
        <div className="rounded-lg bg-slate-50 border border-slate-200 p-4">
          <div className="mb-2 text-xs font-semibold text-slate-600 uppercase tracking-wider">
            Attachments ({attachments.length})
          </div>
          <div className="grid grid-cols-3 sm:grid-cols-4 md:grid-cols-5 lg:grid-cols-6 gap-3">
            {attachments.map((att) => (
              <AttachmentCard 
                key={att.localId} 
                att={att} 
                onRemove={() => removeAttachment(att.localId)} 
              />
            ))}
          </div>
        </div>
      )}

      {/* Attachment toolbar and upload area */}
      {showAttachmentUI && (
        <div className="animate-in fade-in slide-in-from-top-2 duration-200">
          <AttachmentToolbar 
            fileInputRefs={fileInputRefs}
            onAddFiles={addFiles}
          />
        </div>
      )}

      {/* Message input area */}
      <div className="flex gap-2">
        <textarea
          ref={textareaRef}
          rows={1}
          value={value}
          onChange={(e) => setValue(e.target.value)}
          onKeyDown={handleKeyDown}
          className="flex-1 resize-none rounded-lg border border-slate-300 px-4 py-3 text-sm bg-white text-slate-900 placeholder-slate-400 outline-none focus:border-blue-500 focus:ring-2 focus:ring-blue-100 transition-all duration-200 leading-relaxed"
          placeholder="Type your message… (Shift+Enter for new line)"
          disabled={isSending}
        />
        
        {/* Action buttons group */}
        <div className="flex gap-2 self-end">
          {/* Toggle attachment UI */}
          <button
            type="button"
            onClick={() => setShowAttachmentUI(!showAttachmentUI)}
            className={`rounded-lg px-3 py-3 transition-all duration-200 ${
              showAttachmentUI
                ? 'bg-blue-500 text-white shadow-lg hover:bg-blue-600'
                : 'bg-slate-200 text-slate-700 hover:bg-slate-300'
            } active:scale-95`}
            title="Add attachments"
            disabled={isSending}
          >
            <span className="text-lg">📎</span>
          </button>

          {/* Create Image button */}
          <button
            type="button"
            onClick={handleCreateImage}
            disabled={isSending || value.trim().length === 0}
            className="rounded-lg bg-purple-600 px-5 py-3 text-sm font-semibold text-white shadow-md hover:bg-purple-700 disabled:cursor-not-allowed disabled:opacity-50 disabled:bg-slate-400 transition-all duration-200 active:scale-95 flex items-center gap-2"
            title="Generate image from text"
          >
            <span className="text-lg">🎨</span>
            <span className="hidden sm:inline">Create Image</span>
          </button>

          {/* Send button */}
          <button
            type="submit"
            disabled={isSending || (value.trim().length === 0 && attachments.length === 0)}
            className="rounded-lg bg-blue-600 px-5 py-3 text-sm font-semibold text-white shadow-md hover:bg-blue-700 disabled:cursor-not-allowed disabled:opacity-50 disabled:bg-slate-400 transition-all duration-200 active:scale-95"
          >
            {isSending ? (
              <div className="flex items-center gap-2">
                <span className="inline-block h-4 w-4 animate-spin rounded-full border-2 border-white border-r-transparent" />
                Sending
              </div>
            ) : (
              'Send'
            )}
          </button>
        </div>
      </div>

      {/* Help text */}
      <div className="text-xs text-slate-500 text-center">
        Drag files or click the attachment button • Shift+Enter for new line
      </div>
    </form>
  );
}

