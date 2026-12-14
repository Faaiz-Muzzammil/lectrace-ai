import { ArrowUpRight } from "lucide-react";
import Link from "next/link";
import type { ReactNode } from "react";
import { Mark } from "@/components/Mark";
import { SiteMotion } from "@/components/site/SiteMotion";
import { SiteNav } from "@/components/site/SiteNav";
import { ThemeSwitch } from "@/components/theme";
import "./site.css";

export default function SiteLayout({ children }: { children: ReactNode }) {
  return (
    <>
      <SiteMotion />
      <a href="#main" className="skip">Skip to content</a>
      <header className="sitebar">
        <div className="sitebar-in">
          <Link href="/" className="wordmark" aria-label="Lectrace AI home">
            <Mark />
            Lectrace <span>AI</span>
          </Link>
          <SiteNav />
          <ThemeSwitch className="sitebar-theme" />
          <Link href="/courses" className="btn sm">
            Open the app <ArrowUpRight size={15} aria-hidden />
          </Link>
        </div>
      </header>
      <main id="main">{children}</main>
      <footer className="sitefoot theme-dark">
        <div className="sitefoot-in">
          <div className="foot-mark">
            <Link href="/" className="wordmark" aria-label="Lectrace AI home">
              <Mark />
              Lectrace <span>AI</span>
            </Link>
            <p>Every question, traced to the lecture. Built for the week before the exam.</p>
          </div>
          <nav className="foot-col" aria-label="Product">
            <p>Product</p>
            <ul>
              <li><Link href="/courses">Your courses</Link></li>
              <li><Link href="/#how">How it works</Link></li>
              <li><Link href="/#helpers">The six helpers</Link></li>
            </ul>
          </nav>
          <nav className="foot-col" aria-label="Guide">
            <p>Guide</p>
            <ul>
              <li><Link href="/guide#start">Getting started</Link></li>
              <li><Link href="/guide#results">Reading results</Link></li>
              <li><Link href="/guide#troubleshooting">Troubleshooting</Link></li>
            </ul>
          </nav>
          <nav className="foot-col" aria-label="Trust">
            <p>Trust</p>
            <ul>
              <li><Link href="/guide#how-it-checks">How it checks</Link></li>
              <li><Link href="/guide#privacy">Privacy</Link></li>
              <li><Link href="/guide#evaluators">For evaluators</Link></li>
            </ul>
          </nav>
          <p className="foot-big" aria-hidden>Lectrace</p>
          <p className="credits">
            Built by Faaiz Muzzammil and Muhammad Masood Zaman for the Generative AI for Education course. Runs on your machine; nothing is
            trained on your papers.
          </p>
        </div>
      </footer>
    </>
  );
}
