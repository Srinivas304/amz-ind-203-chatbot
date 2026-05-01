import { useState, type FormEvent } from 'react';

type InputBarProps = {
  isSending: boolean;
  onSend: (message: string) => void;
};

export function InputBar({ isSending, onSend }: InputBarProps) {
  const [value, setValue] = useState('');

  function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const trimmed = value.trim();
    if (!trimmed || isSending) return;

    onSend(trimmed);
    setValue('');
  }

  return (
    <form className="mt-3 flex gap-2" onSubmit={handleSubmit}>
      <input
        type="text"
        value={value}
        onChange={(event) => setValue(event.target.value)}
        className="flex-1 rounded-md border border-slate-300 px-3 py-2 text-sm outline-none focus:border-slate-500"
        placeholder="Type your message"
        disabled={isSending}
      />
      <button
        type="submit"
        disabled={isSending || value.trim().length === 0}
        className="rounded-md bg-slate-900 px-4 py-2 text-sm font-medium text-white disabled:cursor-not-allowed disabled:opacity-60"
      >
        {isSending ? 'Sending...' : 'Send'}
      </button>
    </form>
  );
}
