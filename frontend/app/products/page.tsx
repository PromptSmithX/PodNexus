import { Suspense } from "react";
import { Products } from "@/components/products";
import { Loading } from "@/components/common";
export default function ProductsPage() {
  return (
    <Suspense fallback={<Loading />}>
      <Products />
    </Suspense>
  );
}
