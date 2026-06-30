import type { TicketPriority } from '../../types';

interface PriorityBadgeProps {
  priority: TicketPriority;
}

const priorityStyles: Record<TicketPriority, string> = {
  High: 'bg-rose-100 text-rose-800 ring-1 ring-rose-300',
  Medium: 'bg-amber-100 text-amber-800 ring-1 ring-amber-300',
  Low: 'bg-emerald-100 text-emerald-800 ring-1 ring-emerald-300',
};

export function PriorityBadge({ priority }: PriorityBadgeProps) {
  return (
    <span className={`inline-flex items-center rounded-full px-2.5 py-1 text-xs font-semibold ${priorityStyles[priority]}`}>
      {priority}
    </span>
  );
}
