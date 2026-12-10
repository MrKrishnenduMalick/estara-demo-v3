import Link from "next/link";
import type { ReactNode } from "react";

export function Mark({ size = 22 }: { size?: number }) {
  return (
    <svg width={size} height={size} viewBox="0 0 24 24" aria-hidden="true">
      <rect x="3" y="7" width="7" height="14" fill="none" stroke="var(--verdigris)" strokeWidth="1.8" />
      <rect x="12" y="3" width="9" height="18" fill="none" stroke="var(--ink)" strokeWidth="1.8" />
      <rect x="15" y="8" width="3" height="3" fill="var(--brass)" />
    </svg>
  );
}

export function SiteShell({ children }: { children: ReactNode }) {
  return (
    <>
      <header className="site-header">
        <div className="inner">
          <Link href="/" className="brand" style={{ padding: 0 }}><Mark /> ESTARA</Link>
          <nav className="site-nav" aria-label="Main">
            <Link className="btn ghost hide-s" href="/properties/">Properties</Link>
            <Link className="btn ghost" href="/talk/">Talk to Priya</Link>
            <Link className="btn" href="/login/">Sign in</Link>
          </nav>
        </div>
      </header>
      <main>{children}</main>
      <footer className="footer">
        <div className="container stack-s">
          <p>ESTARA demo by Estara Realty. Every property, developer and person here is fictional.</p>
          <p>Prices are illustrative; amounts in US dollars are approximate, at fixed demo rates.</p>
        </div>
      </footer>
    </>
  );
}
