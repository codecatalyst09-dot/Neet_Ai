import { Analytics } from "@vercel/analytics/next";
import type { Metadata, Viewport } from "next";
import localFont from "next/font/local";
import { InlineScript } from "@/components/inline-script";
import { MotionRoot } from "@/components/motion-root";
import { Toaster } from "@/components/ui/toast";
import "./globals.css";

const ui = localFont({ variable: "--font-ui", src: "./fonts/geist.woff2", weight: "100 900" });
const head = localFont({ variable: "--font-head", src: "./fonts/lexend.woff2", weight: "100 900" }); // drawn to be easy to read, with round letters like the bubbles
// no automatic fallback on the first: it would supply the Greek letters before the STIX ones get a chance
const question = localFont({ variable: "--font-question-latin", weight: "400 700", adjustFontFallback: false, src: [{ path: "./fonts/stix.woff2", style: "normal" }, { path: "./fonts/stix-italic.woff2", style: "italic" }] });
const greek = localFont({ variable: "--font-question-greek", weight: "400 700", preload: false, adjustFontFallback: false, src: [{ path: "./fonts/stix-greek.woff2", style: "normal" }, { path: "./fonts/stix-greek-italic.woff2", style: "italic" }] });

export const metadata: Metadata = {
  title: { default: "NEET AI: mock tests from real papers", template: "%s · NEET AI" },
  description: "Full NEET mock tests built from two decades of previous-year questions and a coaching question bank, mapped to the current syllabus, with chapter-level analysis.",
};
export const viewport: Viewport = { width: "device-width", initialScale: 1 };

export default function RootLayout({ children }: LayoutProps<"/">) {
  return (
    <html lang="en" className={`${ui.variable} ${head.variable} ${question.variable} ${greek.variable} antialiased`} suppressHydrationWarning>
      <body>
        <InlineScript html={`try{if(localStorage.getItem("theme")==="dark")document.documentElement.dataset.theme="dark"}catch(e){}`} />
        <MotionRoot>{children}</MotionRoot>
        <Toaster />
        {process.env.VERCEL && <Analytics />}{/* counts page visits; its script exists only on Vercel */}
      </body>
    </html>
  );
}
