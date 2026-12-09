import { Suspense } from "react";
import { Sources } from "@/components/sources";
import { Loading } from "@/components/common";
export default function SourcesPage() {
  return (
    <Suspense fallback={<Loading />}>
      <Sources />
    </Suspense>
  );
}
