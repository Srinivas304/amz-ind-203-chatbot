import { useMutation, useQuery } from '@tanstack/react-query';
import { useEffect, useState } from 'react';

import { sendMessageToThread, getMessages } from '../../lib/api';
import type { ChatMessage, Message } from '../../types';
import { InputBar } from './InputBar';
import { MessageList } from './MessageList';

interface ChatWindowProps {
  threadId: string;
  onMessagesSaved?: () => void | Promise<void>;
}

type SendPayload = {
  message: string;
  assistantId: string;
};

export function ChatWindow({ threadId, onMessagesSaved }: ChatWindowProps) {
  const [messages, setMessages] = useState<ChatMessage[]>([]);

  // Fetch messages for this thread
  const { data: dbMessages = [], isLoading: isLoadingMessages } = useQuery({
    queryKey: ['messages', threadId],
    queryFn: () => getMessages(threadId),
    enabled: !!threadId,
    refetchOnWindowFocus: false,
  });

  // Load messages from database when they change
  useEffect(() => {
    const chatMessages: ChatMessage[] = dbMessages.map((msg: Message) => ({
      id: msg.id,
      role: msg.role,
      content: msg.content,
    }));
    setMessages(chatMessages);
  }, [dbMessages]);

  const chatMutation = useMutation({
    mutationFn: async ({ message, assistantId }: SendPayload) => {
      await sendMessageToThread(threadId, message, (chunk) => {
        setMessages((current) =>
          current.map((item) =>
            item.id === assistantId
              ? {
                  ...item,
                  content: item.content + chunk,
                }
              : item,
          ),
        );
      });
    },
  });

  function handleSend(message: string) {
    const assistantId = crypto.randomUUID();
    const userMessage: ChatMessage = {
      id: crypto.randomUUID(),
      role: 'user',
      content: message,
    };
    const assistantMessage: ChatMessage = {
      id: assistantId,
      role: 'assistant',
      content: '',
    };

    setMessages((current) => [...current, userMessage, assistantMessage]);

    chatMutation.mutate(
      {
        message,
        assistantId,
      },
      {
        onError: (error) => {
          const errorText = error instanceof Error ? error.message : 'Request failed';
          setMessages((current) =>
            current.map((item) =>
              item.id === assistantId
                ? {
                    ...item,
                    content: `Error: ${errorText}`,
                  }
                : item,
            ),
          );
        },
        onSuccess: async () => {
          await onMessagesSaved?.();
        },
      },
    );
  }

  return (
    <section className="mx-auto flex h-[80vh] w-full max-w-3xl flex-col rounded-xl bg-slate-50 p-4 shadow-sm">
      <h1 className="mb-3 text-lg font-semibold text-slate-900">Chat</h1>
      {isLoadingMessages ? (
        <div className="flex flex-1 items-center justify-center">
          <p className="text-slate-500">Loading messages...</p>
        </div>
      ) : (
        <>
          <MessageList messages={messages} />
          <InputBar isSending={chatMutation.isPending} onSend={handleSend} />
        </>
      )}
    </section>
  );
}
