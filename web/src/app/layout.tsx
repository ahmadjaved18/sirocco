import type { Metadata } from "next";
import { Geist, Geist_Mono } from "next/font/google";
import Link from "next/link";

import "./globals.css";

const geistSans = Geist({
  variable: "--font-geist-sans",
  subsets: ["latin"],
});

const geistMono = Geist_Mono({
  variable: "--font-geist-mono",
  subsets: ["latin"],
});

export const metadata: Metadata = {
  title: "Sirocco — hyperlocal heat + air quality risk",
  description:
    "One risk surface for compound heat and air pollution across Phoenix — which blocks, which hours, who should change plans.",
};

export default function RootLayout({
  children,
}: Readonly<{
  children: React.ReactNode;
}>) {
  return (
    <html
      lang="en"
      className={`${geistSans.variable} ${geistMono.variable} h-full antialiased`}
    >
      <body className="flex min-h-full flex-col bg-[#fafaf9] text-neutral-900 dark:bg-[#0b0b0c] dark:text-neutral-100">
        <header className="sticky top-0 z-20 border-b border-black/[0.07] bg-[#fafaf9]/85 backdrop-blur dark:border-white/10 dark:bg-[#0b0b0c]/85">
          <nav className="mx-auto flex w-full max-w-6xl items-center gap-6 px-5 py-3.5">
            <Link href="/" className="flex items-center gap-2 font-semibold">
              <span className="inline-block h-2 w-2 rounded-full bg-orange-500" />
              Sirocco
            </Link>
            <span className="text-sm text-black/50 dark:text-white/50">
              Phoenix, Arizona
            </span>
          </nav>
        </header>

        <div className="flex-1">{children}</div>

        <footer className="border-t border-black/[0.07] dark:border-white/10">
          <div className="mx-auto w-full max-w-6xl px-5 py-6 text-sm text-black/50 dark:text-white/50">
            <p>
              Hyperlocal temperature from the FortyGuard Temperature API;
              measured pollution from EPA AirData; social vulnerability from
              CDC/ATSDR SVI.
            </p>
            <p className="mt-1">
              Sirocco is a FortyGuard Hackathon &rsquo;26 project — informational
              only, not medical advice.
            </p>
          </div>
        </footer>
      </body>
    </html>
  );
}
