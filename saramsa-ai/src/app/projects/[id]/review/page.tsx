import { redirect } from "next/navigation";

export default async function ProjectReviewPage({ params }: { params: Promise<{ id: string }> }) {
  const { id } = await params;
  redirect(`/projects/${encodeURIComponent(id)}/dashboard/?tab=user-stories&scope=all`);
}
