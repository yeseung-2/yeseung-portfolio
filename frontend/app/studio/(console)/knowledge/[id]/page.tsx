import { KnowledgeEditor } from "@/components/studio/KnowledgeEditor";

export default async function KnowledgeEditorPage({ params }: { params: Promise<{ id: string }> }) {
  const { id } = await params;
  return <KnowledgeEditor documentId={id} />;
}
