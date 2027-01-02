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
    <figure className={narrow ? "max-w-xs mx-auto" : undefined}>
      <ZoomableImage
        src={src}
        alt={alt}
        width={width}
        height={height}
        
      />
      {caption && (
        <figcaption>{caption}</figcaption>
      )}
    </figure>
  );
}
