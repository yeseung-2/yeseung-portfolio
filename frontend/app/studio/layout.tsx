import type { Metadata } from "next";
import "./studio.css";

export const metadata: Metadata = {
  title: { default: "Studio", template: "%s · Studio" },
  robots: { index: false, follow: false },
};

export default function StudioLayout({ children }: { children: React.ReactNode }) {
  return <div className="studio min-h-dvh">{children}</div>;
}
