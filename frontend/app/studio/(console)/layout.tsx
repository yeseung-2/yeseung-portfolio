import { Suspense } from "react";
import { AdminFrame } from "@/components/studio/AdminFrame";
import { mockContent } from "@/lib/mode";

export default function ConsoleLayout({ children }: { children: React.ReactNode }) {
  return (
    <Suspense fallback={<p className="p-8 text-sm text-muted">Studio를 여는 중</p>}>
      <AdminFrame showReview={mockContent}>{children}</AdminFrame>
    </Suspense>
  );
}
