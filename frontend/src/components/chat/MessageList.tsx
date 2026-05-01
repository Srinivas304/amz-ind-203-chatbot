import type { ChatMessage } from '../../types';

type MessageListProps = {
  messages: ChatMessage[];
};

export function MessageList({ messages }: MessageListProps) {
  return (
    <div className="flex-1 space-y-3 overflow-y-auto rounded-lg border border-slate-200 bg-white p-4">
      {messages.length === 0 ? (
        <p className="text-sm text-slate-500">Start the conversation by sending a message.</p>
      ) : null}

      {messages.map((message) => {
        const isUser = message.role === 'user';

        return (
          <div
            key={message.id}
            className={`rounded-md p-3 text-sm text-justify ${
              isUser ? 'ml-auto max-w-[80%] bg-slate-900 text-white' : 'mr-auto max-w-[80%] bg-slate-100 text-slate-900'
            }`}
          >
            {message.content || (isUser ? '' : '...')}
          </div>
        );
      })}
    </div>
  );
}
