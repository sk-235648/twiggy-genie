import type { Metadata, Viewport } from "next";
import { Bricolage_Grotesque, Figtree } from "next/font/google";

import "./globals.css";

// Served from our own site. The rupee sign is part of "latin-ext".
const figtree = Figtree({ subsets: ["latin", "latin-ext"], variable: "--font-figtree" });
const bricolage = Bricolage_Grotesque({
  subsets: ["latin", "latin-ext"], variable: "--font-bricolage",
});

export const metadata: Metadata = {
  title: { default: "Twiggy Genie", template: "%s · Twiggy Genie" },
  description: "Tell Genie what you feel like eating. It finds dishes that fit your diet, "
    + "allergens and budget, and orders only after your yes.",
};

export const viewport: Viewport = {
  themeColor: "#faf6ef",
  // The input stays visible above the keyboard of a phone.
  interactiveWidget: "resizes-content",
};

export default function RootLayout({ children }: LayoutProps<"/">) {
  return (
    <html lang="en" className={`${figtree.variable} ${bricolage.variable}`}>
      <body className="min-h-dvh antialiased">{children}</body>
    </html>
  );
}
