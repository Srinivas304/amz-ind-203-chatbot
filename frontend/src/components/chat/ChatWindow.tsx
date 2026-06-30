import { useMutation, useQuery } from '@tanstack/react-query';
import { useEffect, useState } from 'react';

import { sendMessageToThread, getMessages, uploadAttachment } from '../../lib/api';
import { isComparisonPrompt } from '../../lib/markdown-utils';
import type { ChatMessage, LocalAttachment, Message, ChatResponseMode } from '../../types';
import { InputBar } from './InputBar';
import { MessageList } from './MessageList';

interface ChatWindowProps {
  threadId: string;
  onMessagesSaved?: () => void | Promise<void>;
}

type SendPayload = {
  message: string;
  assistantId: string;
  attachmentIds: string[];
  responseMode: ChatResponseMode;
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
    mutationFn: async ({ message, assistantId, attachmentIds, responseMode }: SendPayload) => {
      await sendMessageToThread(threadId, message, (chunk) => {
        setMessages((current) =>
          current.map((item) =>
            item.id === assistantId
              ? {
                  ...item,
                  content: item.content + chunk,
                  isStreaming: true,
                }
              : item,
          ),
        );
      }, undefined, attachmentIds, responseMode);
    },
  });

  async function handleSend(
    message: string,
    localAttachments: LocalAttachment[],
    responseMode: ChatResponseMode,
  ) {
    const assistantId = crypto.randomUUID();
    const expectsComparisonTable = isComparisonPrompt(message);

    // Optimistically add user message with local attachment previews
    const userMessage: ChatMessage = {
      id: crypto.randomUUID(),
      role: 'user',
      content: message,
      attachments: localAttachments,
    };
    const assistantMessage: ChatMessage = {
      id: assistantId,
      role: 'assistant',
      content: '',
      isStreaming: true,
      expectsComparisonTable,
    };

    setMessages((current) => [...current, userMessage, assistantMessage]);

    // Upload files and collect backend IDs
    const attachmentIds: string[] = [];
    const uploadErrors: string[] = [];
    for (const att of localAttachments) {
      try {
        const result = await uploadAttachment(att.file);
        attachmentIds.push(result.id);
      } catch (error) {
        const errorText = error instanceof Error ? error.message : 'Upload failed';
        uploadErrors.push(`${att.file.name}: ${errorText}`);
      }
    }

    if (uploadErrors.length > 0) {
      setMessages((current) =>
        current.map((item) =>
          item.id === assistantId
            ? {
                ...item,
                content:
                  `Some attachments could not be uploaded:\n${uploadErrors.map((e) => `- ${e}`).join('\n')}\n\n` + item.content,
              }
            : item,
        ),
      );
    }

    chatMutation.mutate(
      { message, assistantId, attachmentIds, responseMode },
      {
        onError: (error) => {
          const errorText = error instanceof Error ? error.message : 'Request failed';
          setMessages((current) =>
            current.map((item) =>
              item.id === assistantId
                ? { ...item, content: `Error: ${errorText}`, isStreaming: false }
                : item,
            ),
          );
        },
        onSuccess: async () => {
          setMessages((current) =>
            current.map((item) =>
              item.id === assistantId
                ? { ...item, isStreaming: false }
                : item,
            ),
          );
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

