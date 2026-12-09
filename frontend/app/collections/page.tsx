import { Suspense } from "react";
import { Collections } from "@/components/collections";
import { Loading } from "@/components/common";
export default function CollectionsPage() {
  return (
    <Suspense fallback={<Loading />}>
      <Collections />
    </Suspense>
  );
}
