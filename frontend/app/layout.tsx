import type { Metadata, Viewport } from "next";
import { Geist, Geist_Mono, Source_Serif_4 } from "next/font/google";
import type { ReactNode } from "react";
import { THEME_SCRIPT } from "@/components/theme";
import { Providers } from "@/components/ui";
import "./globals.css";

// Three faces, each with one job (Monochrome):
//   Geist           headlines and the interface: one precise sans, hierarchy by size and weight
//   Source Serif 4  the exam paper and the lectures (question wording, quotes), and the italic accent in headlines
//   Geist Mono      weeks, file types and commands only
const sans = Geist({ subsets: ["latin"], variable: "--font-ui", display: "swap" });
const paper = Source_Serif_4({ subsets: ["latin"], style: ["normal", "italic"], variable: "--font-paper", display: "swap" });
const mono = Geist_Mono({ subsets: ["latin"], variable: "--font-code", display: "swap" });

export const metadata: Metadata = {
  title: { default: "Lectrace AI: every question, traced to the lecture", template: "%s · Lectrace AI" },
  description:
    "Lectrace checks each exam question against the lectures you gave, week by week, and shows you any question about something not yet taught.",
};

export const viewport: Viewport = {
  themeColor: [
    { media: "(prefers-color-scheme: light)", color: "#ffffff" },
    { media: "(prefers-color-scheme: dark)", color: "#0a0a0a" },
  ],
  colorScheme: "light dark",
};

export default function RootLayout({ children }: { children: ReactNode }) {
  return (
    <html
      lang="en"
      data-scroll-behavior="smooth"
      className={`${sans.variable} ${paper.variable} ${mono.variable}`}
      suppressHydrationWarning
    >
      <head>
        {/* Sets data-theme before the first paint; see components/theme.tsx. */}
        <script dangerouslySetInnerHTML={{ __html: THEME_SCRIPT }} />
      </head>
      <body>
        <Providers>{children}</Providers>
      </body>
    </html>
  );
}
