import { apiChatClient } from "@/lib/chat/api-client";
import { mockChatClient } from "@/lib/chat/mock-client";
import { mockChat } from "@/lib/mode";
import type { ChatClient } from "@/lib/chat/types";

export function getChatClient(): ChatClient {
  return mockChat ? mockChatClient : apiChatClient;
}
