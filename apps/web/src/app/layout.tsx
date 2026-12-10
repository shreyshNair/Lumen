import type { Metadata } from "next";
import Link from "next/link";
import { Navigation } from "@/components/Navigation";
// Fonts are bundled from npm (Fontsource) so builds never fetch from Google Fonts at build time.
import "@fontsource/instrument-serif/latin-400.css";
import "@fontsource/ibm-plex-sans/latin-400.css";
import "@fontsource/ibm-plex-sans/latin-500.css";
import "@fontsource/ibm-plex-sans/latin-600.css";
import "@fontsource/ibm-plex-mono/latin-400.css";
import "@fontsource/ibm-plex-mono/latin-500.css";
import "./globals.css";

export const metadata: Metadata = {
  title: "Lumen — signal in the noise",
  description: "A calibrated, cited, manipulation-resistant AI research desk. Educational only.",
};

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="en">
      <body className="font-sans antialiased">
        <a href="#main" className="sr-only focus:not-sr-only focus:absolute focus:left-4 focus:top-4 focus:z-20 focus:rounded focus:bg-panel focus:px-3 focus:py-2">
          Skip to content
        </a>
        <header className="site-header">
          <div className="shell header-inner">
            <Link href="/" aria-label="Lumen home" className="wordmark">
              <span className="brand-mark" aria-hidden="true">✳</span> Lumen
            </Link>
            <Navigation />
          </div>
        </header>
        <main id="main" className="shell site-main">{children}</main>
        <footer className="border-t border-line px-6 py-6 text-center text-xs text-muted">
          Educational research tool, not investment advice. Paper trades only, on a dated snapshot of public NSE data. No returns are promised.
          Probabilities are uncertain estimates, never promised returns.
        </footer>
      </body>
    </html>
  );
}
