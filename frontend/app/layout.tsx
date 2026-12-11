import type { Metadata } from "next";
import "./globals.css";

export const metadata: Metadata = {
  title: "Neurion Gov",
  description: "AI-alapú döntéstámogató és ügyintézést támogató kutatási prototípus"
};

export default function RootLayout({
  children
}: Readonly<{
  children: React.ReactNode;
}>) {
  return (
    <html lang="hu">
      <body>{children}</body>
    </html>
  );
}
