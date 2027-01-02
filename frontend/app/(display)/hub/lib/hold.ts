// Things that must not be interrupted by the screensaver: a video playing
// over the hub, the on-screen keyboard mid-word. A page sets a hold; the
// idle redirect re-arms instead of leaving while any hold is set.

const holds = new Set<string>();

export function setIdleHold(key: string, on: boolean): void {
  if (on) holds.add(key);
  else holds.delete(key);
}

export function idleHeld(): boolean {
  return holds.size > 0;
}
