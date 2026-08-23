import type { Metadata } from "next";
import { Geist, Geist_Mono } from "next/font/google";
import Link from "next/link";

import { FEATURED_CITIES } from "@/lib/data";
import { getUser } from "@/lib/supabase-auth";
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
    "One risk surface for compound heat and air pollution — see which streets, which hours, before it turns dangerous.",
};

export default async function RootLayout({
  children,
}: Readonly<{
  children: React.ReactNode;
}>) {
  const user = await getUser();

  return (
    <html
      lang="en"
      className={`${geistSans.variable} ${geistMono.variable} h-full antialiased`}
    >
      <body className="flex min-h-full flex-col bg-[#fafaf9] text-neutral-900 dark:bg-[#0b0b0c] dark:text-neutral-100">
        <header className="sticky top-0 z-20 border-b border-black/[0.07] bg-[#fafaf9]/85 backdrop-blur dark:border-white/10 dark:bg-[#0b0b0c]/85">
          <nav className="mx-auto flex w-full max-w-6xl items-center gap-6 px-5 py-3.5">
            <Link href="/" className="flex items-center gap-2 font-semibold">
              <span className="inline-block h-2 w-2 rounded-full bg-emerald-500" />
              Sirocco
            </Link>
            <div className="flex items-center gap-4 overflow-x-auto text-sm">
              {FEATURED_CITIES.map((c) => (
                <Link
                  key={c.id}
                  href={`/city/${c.id}`}
                  className="whitespace-nowrap text-black/60 transition hover:text-black dark:text-white/60 dark:hover:text-white"
                >
                  {c.name}
                </Link>
              ))}
              <Link
                href="/#all-cities"
                className="whitespace-nowrap text-black/60 transition hover:text-black dark:text-white/60 dark:hover:text-white"
              >
                All cities
              </Link>
              <Link
                href="/models"
                className="whitespace-nowrap text-black/60 transition hover:text-black dark:text-white/60 dark:hover:text-white"
              >
                Model
              </Link>
            </div>
            <Link
              href={user ? "/account" : "/login"}
              className="ml-auto whitespace-nowrap rounded-lg border border-black/[0.12] px-3 py-1.5 text-sm transition hover:bg-black/[0.04] dark:border-white/15 dark:hover:bg-white/[0.06]"
            >
              {user ? "My cities" : "Sign in"}
            </Link>
          </nav>
        </header>

        <div className="flex-1">{children}</div>

        <footer className="mt-16 border-t border-black/[0.07] dark:border-white/10">
          <div className="mx-auto w-full max-w-6xl px-5 py-6 text-xs text-black/45 dark:text-white/45">
            <p>
              Forecasts from a machine-learning model over hyperlocal temperature
              and air-quality data.
            </p>
            <p className="mt-1">
              Sirocco is a FortyGuard Hackathon '26 project — informational only,
              not medical advice.
            </p>
          </div>
        </footer>
      </body>
    </html>
  );
}
