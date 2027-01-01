// A screenshot of the app with a caption. The images in public/screenshots
// come from the repository's docs/screenshots (the UX harness: invented data
// only), resized for the web. A click opens it full size.

import { ZoomableImage } from "../ZoomableImage";

interface ScreenshotProps {
  src: string;
  alt: string;
  width: number;
  height: number;
  caption?: string;
  narrow?: boolean;
}

export function Screenshot({ src, alt, width, height, caption, narrow }: ScreenshotProps) {
  return (
    <figure className={`my-8 ${narrow ? "max-w-xs mx-auto" : ""}`}>
      <ZoomableImage
        src={src}
        alt={alt}
        width={width}
        height={height}
        className="w-full h-auto rounded-lg border border-[#0f2a3a]/15 transition-opacity hover:opacity-90"
      />
      {caption && (
        <figcaption className="text-sm text-[#43606f] mt-2 text-center">{caption}</figcaption>
      )}
    </figure>
  );
}
