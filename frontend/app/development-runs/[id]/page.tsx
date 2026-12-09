import { Suspense } from "react";
import { Loading } from "@/components/common";
import { DevelopmentRunDetail } from "@/components/development-runs";
export default async function Page({
  params,
}: {
  params: Promise<{ id: string }>;
}) {
  const { id } = await params;
  return (
    <Suspense fallback={<Loading />}>
      <DevelopmentRunDetail id={id} />
    </Suspense>
  );
}
