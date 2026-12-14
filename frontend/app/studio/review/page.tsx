import { notFound } from "next/navigation";
import { ReviewWorkspace } from "@/components/studio/ReviewWorkspace";
import { mockContent } from "@/lib/mode";

export default function ReviewPage() {
  if (!mockContent) notFound();
  return <ReviewWorkspace />;
}
