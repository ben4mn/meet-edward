// What Today's home draws after its first paint, gathered into one async
// chunk: the flow of records and the composer. TodayView reaches this module
// only through `import()` (lib/lazyComponent), never statically. Keep it that
// way — __tests__/firstLoadBundle.test.ts pins it.

export { HomeFlow } from "@/components/chat/ChatSidebar";
export { HomeComposer } from "./HomeComposer";
