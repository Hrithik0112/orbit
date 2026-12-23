import type { Metadata } from "next";
import "./globals.css";
export const metadata: Metadata = { title: "Orbit · Ideas in motion", description: "A thoughtful workspace for campaign planning, approval, and experimentation." };
export default function RootLayout({ children }: Readonly<{ children: React.ReactNode }>) {
  return <html lang="en"><body>{children}</body></html>;
}
