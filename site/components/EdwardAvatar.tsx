import { cn } from "@/lib/utils";

/** His portrait: the app icon's picture of him, round. The live one is components/home/Edward.tsx. */
export function EdwardAvatar({ size = 32, className }: { size?: number; className?: string }) {
  return (
    // eslint-disable-next-line @next/next/no-img-element
    <img src="/edward/face.webp" alt="" width={size} height={size} className={cn("rounded-full shrink-0", className)} />
  );
}
