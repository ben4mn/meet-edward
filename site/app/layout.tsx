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

const TITLE = "Edward: what happens when you give an AI tools instead of rules";
const DESCRIPTION =
  "Edward is an open-source AI assistant that runs on your own Mac, and an experiment in giving an AI tools instead of rules. He remembers what you tell him. Sometimes he turns into a duck.";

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
        alt: "Edward, a small round robot, waving",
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
    url: "https://4mn.org",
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
