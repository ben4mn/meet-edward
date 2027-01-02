# Media, and the ping turn's words

How Edward sees what people send him (photos, stickers, GIFs, PDFs, voice messages, videos, links), and what a ping's reply turn reads. He gets the picture itself, not a second model's description, and the whole message, not its first 200 characters. The runner that uses this is in [pings.md](pings.md).

## Refs and `media.view`

`services/media/__init__.py::view(ref)` is the one call: the toolset's `look` and the ping turn both come through it. It is lazy, so importing the package never pulls the converters in; the body is `services/media/viewer.py`.

| Ref | Resolved by | Notes |
|---|---|---|
| `attachment:<rowid>` | the listener's `find_attachment` (this process has Full Disk Access) | "that attachment isn't on this Mac yet" when Messages hasn't downloaded it |
| `file:<id>` | `file_storage_service.get_file_path` | a PWA upload |
| a local path | `realpath`, then the backend user's home, the temp dirs, `/Volumes` or file storage | never inside a credential store (`.ssh`, `Keychains`, `.codex`, `.gnupg`, `.aws`, a `.env`, `auth.json`, `.jwt_secret`, `.setup_code`) |
| anything else (a URL; `media:<id>` until the media store lands) | — | `MediaView(error="unsupported: …")`, and `look` uses its own path |

The file is opened with `O_NOFOLLOW` and read from that descriptor; its first bytes must be the media it claims to be (`convert.sniff`: JPEG, PNG, GIF, WebP, HEIF, TIFF, BMP, PDF, MOV/MP4, M4A, CAF, AMR, MP3, WAV, AIFF). A `.png` that is really a text file is refused and its text is never returned; any other file is named with its size, never read. Images are converted from a private copy, so a link swapped in after the check is never followed. The path roots are the whole home folder: a viewer that only opens pictures, PDFs, video and sound needs no narrower list. `EDWARD_MEDIA=off` answers `unsupported:`. `view` never raises.

| Kind | What comes back |
|---|---|
| image (HEIC, PNG, WebP, a sticker, a link-preview `.pluginPayloadAttachment`) | one JPEG, long edge ≤ 1,600 px, never upscaled; transparency lands on white. An animated GIF gives up to 4 frames when the media helper is built (else its first frame). The text is `attachment:12345 · image · IMG_0001.heic · 2.1 MB` plus the description once the describer has one |
| pdf | the bytes for a document block when ≤ 15 MB and ≤ 100 pages (page objects counted; no pypdf). Bigger: a note, plus the PDF's text through the media helper when it is built |
| video | 6 evenly spaced frames and what is said in it (below); `qlmanage`'s poster frame without the helper |
| audio | the words (below) |
| other files | kind, name and size |

## Conversion

`services/media/convert.py`, with the Mac's own tools only — no ffmpeg, no Pillow. **No `brew install` for media: a plain `brew install` can upgrade `python@3.12` off its Full Disk Access path** (the grant is tied to the interpreter's path).
- `sips -g pixelWidth -g pixelHeight`, then `sips -s format jpeg -s formatOptions 82 [-Z 1600 only when the long edge is over 1,600] src --out dst`. `attachment_vision._to_jpeg` uses the same builder.
- `run(argv, timeout_s)` starts every child in its own process group and kills the group on timeout, so nothing is left orphaned. Work happens in a private temp dir that is deleted after. Nothing is copied to disk to keep.

## Sound and video

`services/media/av.py`:
- **A voice message** (Messages records Opus in a `.caf`) → `afconvert -f m4af -d aac` → ElevenLabs Scribe (`voice_service.VoiceService().transcribe`, bytes; run in its own short event loop inside the viewer's worker thread). No `ELEVENLABS_API_KEY`: "I can't listen to it yet".
- **A video** → frames through the media helper, and its sound via `avconvert -p PresetAppleM4A` (exit 205: no sound) → Scribe.
- Transcripts are cached per file (path, size, mtime), so a recording is paid for once, and noted as the ref's description, so the thread's placeholder and saved history carry the words. Errors name only their class: an HTTP error's URL can carry the key.

**The media helper** (`services/media/mediatool.py`; source `backend/tools/media/edward_mediatool.swift`): one small binary over AVFoundation, ImageIO and PDFKit — `probe`, `frames` (movies and animated images), `pdf` (text), `selftest`. `setup.sh` builds it (unless `--no-helpers`), or run `bash backend/scripts/build_mediatool.sh` yourself (it needs the Xcode command-line tools' `swiftc`: a temp build, a self-test, then into `~/edward-media/bin/edward-mediatool`; `EDWARD_MEDIATOOL` names another path). The runtime only locates it and falls back without it: videos get a poster frame only and a GIF its first frame. `tests/test_media_av.py` compiles it (about 4 s) and runs it on its own self-test movie and a generated GIF.

### Adapting this

Media leans on macOS tools (`sips`, `qlmanage`, `afconvert`, `avconvert`) and the Swift helper built on the host Mac — an `ADAPT:` seam in `services/media/mediatool.py`; see [ADAPTING.md](../ADAPTING.md).

## Links

`services/media/links.py::read_links(text, message_rowid=…, sender_known=…)` reads the links in a ping before the turn, so "@edward which of these is cheapest?" doesn't start with three fetches:
1. **iMessage's own preview first**: the URL balloon's `payload_data` is an NSKeyedArchiver `LPLinkMetadata` (title, summary, site; `services/media/linkmeta.py`) — free, offline, and right even for pages that block bots or need a login. Its picture is the message's `.pluginPayloadAttachment`, which arrives with the attachments.
2. **Then the page**, only through `services/netguard.py::guarded_get`: public unicast addresses only (no loopback, LAN, link-local metadata, CGNAT/tailnet, mapped or NAT64 tricks), every redirect hop checked before it is requested, the connected peer checked again, at most 2 MB in 8 s; the main text through trafilatura, capped at 4,000 characters.

Never opened automatically: a link whose path or query looks like signing in or confirming (`token`, `code`, `verify`, `confirm`, `unsubscribe`, `reset`, `magic`, `login`, `auth`, `approve`, `rsvp`, `otp`) — opening it could act as the owner — and any link from a number the owner doesn't know. The turn can still open them deliberately. Page text reaches the trigger fenced as `<untrusted source="page …">`.

## Into a ping turn

`services/pings/context.py::gather(ping)` gathers everything the reply turn reads in one call, each source bounded at 25 s and left out when it fails — and each media item at 20 s on its own (`context.ITEM_TIMEOUT_S`; the items convert side by side, and the image budget and the one PDF hold across them), so one video whose sound takes a while never costs the photos beside it. An item still converting at its bound is listed in the trigger under "Still processing when you were asked" with its `look("attachment:<rowid>")` call:
- the chat's last 20 lines (Edward's own marked by the listener, the read-back index or his signature) and the roster with contact names;
- this message's photos and files, then the thread's photos and voice messages from the last 30 minutes, newest first, through `media.hooks.turn_attachments` → `services/media/present.py`: at most **6 images** (an animation's frames count one each; images past the budget are listed, never converted) and **one PDF ≤ 8 MB** inline, each named by a label that carries its ref (`attachment:12345 · IMG_0001.heic · from Parker 7:20 pm`). `_build_human_message` puts `[Uploaded image: <label>]` before each block. Transcripts, a video's words, "too big — look(…)" and "not downloaded yet" ride as short text notes;
- the links, read as above;
- the trigger (`services/pings/render.py::build_trigger`, below). The runner passes the trigger and attachments to the turn and adds `media_counts` to `CURRENT_PING["media"]`.

**Request-size caps** (the Claude API rejects bodies over 32 MB):

| Scope | Cap |
|---|---|
| The trigger | ≤ 6 images, ≤ 1 PDF of ≤ 8 MB |
| One `look` call | ≤ 6 images; a PDF document only when ≤ 15 MB and ≤ 100 pages |
| One turn (the trigger and every `look`) | ≤ 40 images and ≤ 15 MB of raw media — `look` keeps this counter, seeded from `CURRENT_PING["media"]` |

## Saved history

A photo is paid for once, in its turn. At checkpoint, `services/media/dehydrate.py::strip_media_blocks` — called once, by `history_window.strip_media_blocks` in `streaming._checkpoint_messages` — replaces every image and PDF block in a `HumanMessage` or `ToolMessage`, in place and on copies only, with one line:

```
[image attachment:12345 — not kept in this history: "screenshot of a concert ticket order". look("attachment:12345") to see it again]
```

The ref comes from the label block before the image (`attachment:`/`media:`/`file:`, or a PWA upload's `file_id`), the description from `media.hooks.describe_ref`. The attachment metadata keeps its `block_index` and is marked `"dehydrated": true`; `routers/conversations.py::serialize_checkpoint_message` still shows a dehydrated PWA upload as its photo chip. One label names a run of images (a `look` result's pages); an image a person sent with no ref is kept whole, since nothing could open it again. `EDWARD_MEDIA=off` keeps a person's images as they were and still strips a `look` result. Without `services.media`, the window's own code does the same job.

## The ping turn's words

- **The trigger** (`services/pings/render.py`, pure): `[PING] 7:28 pm, Wed Oct 7 — iMessage`; the chat's name, id and roster with how to reply there (`send_message(chat_id="…")`); who asked and whether it is the owner (an unknown number says so); retry and stale notes ("This came in 47 minutes ago while you were offline — open with a short apology"); **the whole message**; the last 20 lines labelled with the owner's name (`owner.owner_name()`), `Edward` or the contact (1,500 characters a line, 12K in all, newest kept, the ping itself not repeated); the photos and files attached below; the links as read. Everything other people wrote, a friend's ask included, is fenced in `<untrusted source="…">`, and `<untrusted` inside it is defanged so a fence can't be closed from inside.
- **The prompt** (`services/pings/prompt.py`): you were asked; reply in the chat; do the thing, or say what you couldn't and why; one message, the answer, not a progress note first. What the turn may share and do for somebody other than the owner is in [pings.md](pings.md#the-reply-turn), with the limits and the fallback sentences.

## Flags

| Env | Default | Effect |
|---|---|---|
| `EDWARD_MEDIA` | `on` | `off`: `view` answers `unsupported:`, no turn attachments, no links read, history keeps its images, placeholders without descriptions |
| `EDWARD_MEDIATOOL` | `~/edward-media/bin/edward-mediatool` | where the media helper is |
| `EDWARD_PING_FRIEND_TURNS_PER_HOUR` | `6` | the per-chat friends' rate |

## Not built yet

A media store (`media:<id>` refs, background descriptions, copies of audio that can expire: `media.hooks.register_imessage` and `media.hooks.enqueue` are wired and inert), and media from Twilio and mail.
