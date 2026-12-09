import { Suspense } from "react";
import { Loading } from "@/components/common";
import { SupplierDetail } from "@/components/suppliers";

export default async function Page({
  params,
}: {
  params: Promise<{ id: string }>;
}) {
  const { id } = await params;
  return (
    <Suspense fallback={<Loading />}>
      <SupplierDetail id={id} />
    </Suspense>
  );
}
