import type { Metadata } from "next";
import "./globals.css";

export const metadata: Metadata = {
  title: "FiscalAI Morocco",
  description: "A source-aware assistant for Moroccan VAT questions.",
};

export default function RootLayout({ children }: Readonly<{ children: React.ReactNode }>) {
  return (
    <html lang="fr">
      <body>{children}</body>
    </html>
  );
}
