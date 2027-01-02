// A photo from the album, onto this phone: the share sheet where there is
// one (Save Image, Messages, AirDrop), a download where there is not.

export type ShareOutcome = "shared" | "downloaded" | "cancelled" | "again" | "failed";

/** The file, kept between the two taps iOS sometimes needs: a share sheet
 *  only opens close to a tap, and a big photo can take longer to arrive. */
let ready: { url: string; file: File } | null = null;

export async function sharePhoto(url: string, name: string): Promise<ShareOutcome> {
  try {
    if (ready?.url !== url) {
      const r = await fetch(url, { credentials: "include" });
      if (!r.ok) return "failed";
      const blob = await r.blob();
      ready = { url, file: new File([blob], name, { type: blob.type || "image/jpeg" }) };
    }
    const { file } = ready;
    if (typeof navigator.canShare === "function" && navigator.canShare({ files: [file] })) {
      try {
        await navigator.share({ files: [file] });
        return "shared";
      } catch (e) {
        const kind = (e as DOMException)?.name;
        if (kind === "AbortError") return "cancelled";
        if (kind === "NotAllowedError") return "again";
      }
    }
    const href = URL.createObjectURL(file);
    const a = document.createElement("a");
    a.href = href;
    a.download = name;
    a.click();
    setTimeout(() => URL.revokeObjectURL(href), 10_000);
    return "downloaded";
  } catch {
    return "failed";
  }
}
