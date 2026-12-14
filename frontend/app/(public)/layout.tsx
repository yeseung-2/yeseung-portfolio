import type { Metadata } from "next";
import { PublicShell } from "@/components/layout/PublicShell";

export const metadata: Metadata = {
  title: {
    default: "Yeseung Koo",
    template: "%s · Yeseung Koo",
  },
  description: "Think deeper. Make it happen.",
};

// The chat lives here, so a conversation survives moving between the site and Explore.
export default function PublicLayout({ children }: { children: React.ReactNode }) {
  return <PublicShell>{children}</PublicShell>;
}
