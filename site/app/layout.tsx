import type { Metadata, Viewport } from "next";
import localFont from "next/font/local";
import "./globals.css";

const geistSans = localFont({
  src: "./fonts/GeistVF.woff",
  variable: "--font-geist-sans",
  weight: "100 900",
});
const geistMono = localFont({
  src: "./fonts/GeistMonoVF.woff",
  variable: "--font-geist-mono",
  weight: "100 900",
});

const TITLE = "Edward, the open-source assistant with a mind of his own";
const DESCRIPTION =
  "Edward remembers what you tell him, keeps the promises he makes, and decides for himself how he looks, how he behaves and what he changes next. Free, open source, and he runs on your own Mac.";

export const metadata: Metadata = {
  metadataBase: new URL("https://meet-edward.com"),
  title: TITLE,
  description: DESCRIPTION,
  keywords: [
    "AI assistant",
    "personal AI",
    "long-term memory",
    "open source",
    "self-hosted",
    "macOS",
    "Apple silicon",
    "Claude API",
    "iMessage",
    "LangGraph",
    "Next.js",
    "FastAPI",
    "PostgreSQL",
    "pgvector",
  ],
  manifest: "/manifest.json",
  robots: "index, follow",
  icons: {
    icon: "/favicon.png",
    apple: "/apple-touch-icon.png",
  },
  openGraph: {
    title: TITLE,
    description: DESCRIPTION,
    type: "website",
    url: "https://meet-edward.com",
    siteName: "Edward",
    images: [
      {
        url: "/og.png",
        width: 1200,
        height: 630,
        alt: "Edward, a small round clay robot, waving",
      },
    ],
  },
  twitter: {
    card: "summary_large_image",
    title: TITLE,
    description: DESCRIPTION,
    creator: "@pennedbyben",
    images: ["/og.png"],
  },
  alternates: {
    canonical: "https://meet-edward.com",
    types: {
      "application/rss+xml": "https://meet-edward.com/feed.xml",
      "application/feed+json": "https://meet-edward.com/feed.json",
    },
  },
};

export const viewport: Viewport = { themeColor: "#a8dcf7" };

const jsonLd = {
  "@context": "https://schema.org",
  "@type": "SoftwareApplication",
  name: "Edward",
  description: DESCRIPTION,
  url: "https://meet-edward.com",
  applicationCategory: "DeveloperApplication",
  operatingSystem: "macOS (Apple silicon)",
  license: "https://www.apache.org/licenses/LICENSE-2.0",
  sameAs: ["https://github.com/ben4mn/meet-edward"],
  offers: {
    "@type": "Offer",
    price: "0",
    priceCurrency: "USD",
  },
  author: {
    "@type": "Person",
    name: "Ben Foreman",
    url: "https://zyroi.com",
  },
};

export default function RootLayout({
  children,
}: Readonly<{
  children: React.ReactNode;
}>) {
  return (
    <html lang="en">
      <head>
        <script
          type="application/ld+json"
          dangerouslySetInnerHTML={{ __html: JSON.stringify(jsonLd) }}
        />
      </head>
      <body
        className={`${geistSans.variable} ${geistMono.variable} antialiased`}
      >
        {children}
      </body>
    </html>
  );
}
