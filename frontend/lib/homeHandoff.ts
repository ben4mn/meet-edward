// What the owner sends from the home's composer. The home hands it over and
// opens a new chat; the chat page takes it once it is on screen and sends it
// there. Sending from the home and then navigating raced the turn's first event:
// a chat that already has its id, opened as a bare /chat, reads as "start a new
// one" (lib/chatRoute.ts) and the answer left the screen.

export interface HomeMessage {
  text: string;
  files?: File[];
}

let waiting: HomeMessage | null = null;

export function handOver(message: HomeMessage): void {
  waiting = message;
}

/** The message, once. */
export function takeHandover(): HomeMessage | null {
  const m = waiting;
  waiting = null;
  return m;
}
