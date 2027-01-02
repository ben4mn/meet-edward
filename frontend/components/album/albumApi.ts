// The album's routes under one base: /api/photo-door for the photo door, /api/hub for
// the owner's Settings panel. Same shapes on both (lib/album.ts). A 401 tells the
// host (the photo door, the owner's login) and comes back as an ordinary failed answer.

export interface AlbumApi {
  call: (path: string, init?: RequestInit) => Promise<Response>;
  send: (path: string, method: string, body?: unknown) => Promise<Response>;
  thumb: (name: string) => string;
  full: (name: string) => string;
}

export const enc = encodeURIComponent;

export function makeAlbumApi(base: string, onUnauthorized: () => void): AlbumApi {
  const call = async (path: string, init: RequestInit = {}) => {
    const r = await fetch(`${base}${path}`, { credentials: "include", ...init });
    if (r.status === 401) onUnauthorized();
    return r;
  };
  return {
    call,
    send: (path, method, body) =>
      call(path, {
        method,
        ...(body === undefined ? {} : { headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) }),
      }),
    thumb: (name) => `${base}/photos/${enc(name)}/thumb`,
    full: (name) => `${base}/photos/${enc(name)}`,
  };
}
