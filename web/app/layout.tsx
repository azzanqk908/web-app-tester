import "./globals.css";
import type { Metadata } from "next";

export const metadata: Metadata = {
  title: "Tester",
  description: "Automated role-by-role review of web apps",
};

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="en">
      <body>{children}</body>
    </html>
  );
}
