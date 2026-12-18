import type { Metadata } from "next";
import "./globals.css";

export const metadata: Metadata = {
  title: "MH Assistant — Super Admin Control Center",
  description: "Enterprise control plane for AI agents, RAG, training, features, customers & signed releases.",
};

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="en">
      <body>{children}</body>
    </html>
  );
}
