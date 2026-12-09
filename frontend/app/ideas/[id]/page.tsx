import { Suspense } from "react";
import { Loading } from "@/components/common";
import { IdeaDetail } from "@/components/idea-detail";

export default async function Page({
  params,
}: {
  params: Promise<{ id: string }>;
}) {
  const { id } = await params;
  return (
    <Suspense fallback={<Loading />}>
      <IdeaDetail id={id} />
    </Suspense>
  );
}
