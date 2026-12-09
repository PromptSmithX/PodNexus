import { Inspector } from "@/components/inspector";
export default async function ProductPage({
  params,
}: {
  params: Promise<{ id: string }>;
}) {
  const { id } = await params;
  return <Inspector id={id} />;
}
