"use client";

// "Message Edward" on the home: the chat's own composer (its draft, attachments
// and memos), starting a new chat. Loaded with import(): it is not on Today's
// first load.

import React, { useEffect } from "react";
import { useRouter } from "next/navigation";
import { InputBar } from "@/components/chat/InputBar";
import { useChat } from "@/lib/ChatContext";
import { handOver } from "@/lib/homeHandoff";

export function HomeComposer() {
  const { startNewChat, voiceEnabled } = useChat();
  const router = useRouter();
  // The composer here is a new chat's, whatever thread was open before.
  useEffect(() => startNewChat(), [startNewChat]);
  return (
    <InputBar
      onSend={(text, files) => {
        handOver({ text, files });
        router.push("/chat");
      }}
      onEnterVoiceMode={() => router.push("/chat?voice=1")}
      isLoading={false}
      voiceEnabled={voiceEnabled}
    />
  );
}
