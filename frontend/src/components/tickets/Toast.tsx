import { useEffect } from 'react';

interface ToastProps {
  kind: 'success' | 'error';
  message: string;
  onClose: () => void;
}

export function Toast({ kind, message, onClose }: ToastProps) {
  useEffect(() => {
    const timer = window.setTimeout(onClose, 3200);
    return () => window.clearTimeout(timer);
  }, [onClose]);

  const styles =
    kind === 'success'
      ? 'border-emerald-300 bg-emerald-50 text-emerald-800'
      : 'border-rose-300 bg-rose-50 text-rose-800';

  return (
    <div className={`fixed right-4 top-4 z-50 max-w-md rounded-xl border px-4 py-3 text-sm font-medium shadow-lg ${styles}`}>
      <div className="flex items-start justify-between gap-4">
        <p>{message}</p>
        <button
          onClick={onClose}
          className="rounded-md px-2 py-1 text-xs font-semibold text-slate-700 hover:bg-white/70"
        >
          Dismiss
        </button>
      </div>
    </div>
  );
}
