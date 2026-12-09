import { Suspense } from "react";
import { Loading } from "@/components/common";
import { OpportunityDetail } from "@/components/opportunity-detail";

export default async function Page({
  params,
}: {
  params: Promise<{ id: string }>;
}) {
  const { id } = await params;
  return (
    <Suspense fallback={<Loading />}>
      <OpportunityDetail id={id} />
    </Suspense>
  );
}
