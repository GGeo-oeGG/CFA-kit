import type { Metadata } from "next";

import "./globals.css";

export const metadata: Metadata = {
  title: "CFA kit · store",
  description: "Demo storefront: Next.js in front, FastAPI behind, events on the wire.",
};

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="en">
      <body>{children}</body>
    </html>
  );
}
