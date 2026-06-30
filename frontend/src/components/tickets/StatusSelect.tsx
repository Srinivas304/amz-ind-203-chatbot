import type { TicketStatus } from '../../types';

interface StatusSelectProps {
  value: TicketStatus;
  disabled?: boolean;
  onChange: (value: TicketStatus) => void;
}

const statuses: TicketStatus[] = ['Open', 'In Progress', 'Resolved', 'Closed'];

export function StatusSelect({ value, disabled = false, onChange }: StatusSelectProps) {
  return (
    <select
      value={value}
      disabled={disabled}
      onChange={(event) => onChange(event.target.value as TicketStatus)}
      className="w-full rounded-lg border border-slate-300 bg-white px-2 py-1.5 text-sm text-slate-700 shadow-xs focus:border-cyan-500 focus:outline-hidden"
    >
      {statuses.map((status) => (
        <option key={status} value={status}>
          {status}
        </option>
      ))}
    </select>
  );
}
