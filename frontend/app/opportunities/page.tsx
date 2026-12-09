import { Suspense } from "react";
import { Loading } from "@/components/common";
import { Opportunities } from "@/components/opportunities";

export default function Page() {
  return (
    <Suspense fallback={<Loading />}>
      <Opportunities />
    </Suspense>
  );
}
