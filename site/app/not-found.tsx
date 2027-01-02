import type { Metadata } from "next";
import Link from "next/link";
import { LandingNav } from "@/components/LandingNav";
import { Clouds } from "@/components/Sky";

export const metadata: Metadata = { title: "Not here — Edward" };

export default function NotFound() {
  return (
    <div className="home">
      <LandingNav />
      <main className="lost sky">
        <Clouds />
        <h1>I looked everywhere.</h1>
        <p>There’s no page here. I checked twice.</p>
        {/* eslint-disable-next-line @next/next/no-img-element */}
        <img src="/edward/as-lost.webp" alt="Edward with a magnifying glass, puzzled" width={504} height={480} />
        <Link className="button" href="/">Go home</Link>
      </main>
    </div>
  );
}
