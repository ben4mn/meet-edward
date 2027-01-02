import { photoUrl } from "../lib/hubApi";

/** The album's small copy (routers/hub_album.py). */
export function thumbUrl(name: string): string {
  return `${photoUrl(name)}/thumb`;
}
