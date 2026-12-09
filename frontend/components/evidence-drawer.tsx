"use client";
import * as Dialog from "@radix-ui/react-dialog";
import { useQuery } from "@tanstack/react-query";
import { queries } from "@/lib/api/queries";
import { useLocalCursor } from "@/lib/local-cursor";
import {
  Badge,
  Empty,
  ErrorState,
  ExternalLink,
  Loading,
  Pagination,
  date,
  value,
} from "./common";
import { Button } from "./ui/button";

function DrawerBody({
  productId,
  fieldPath,
  onOpenFullTab,
}: {
  productId: string;
  fieldPath: string;
  onOpenFullTab?: () => void;
}) {
  const page = useLocalCursor();
  const result = useQuery({
    queryKey: ["evidence-drawer", productId, fieldPath, page.cursor],
    queryFn: ({ signal }) =>
      queries.evidence(
        productId,
        { cursor: page.cursor, field_path: fieldPath },
        signal,
      ),
  });

  if (result.isPending) return <Loading />;
  if (result.isError) {
    return (
      <ErrorState
        error={result.error}
        retry={() => {
          void result.refetch();
        }}
      />
    );
  }

  return (
    <div className="space-y-4">
      {result.data.items.length ? (
        <ul className="space-y-3">
          {result.data.items.map((item) => (
            <li
              key={item.id}
              className="rounded-md border border-neutral-200 p-3 text-sm"
            >
              <div className="flex flex-wrap items-center justify-between gap-2">
                <Badge status={item.data_origin} />
                <span className="text-xs text-neutral-500">
                  {date(item.captured_at)}
                </span>
              </div>
              <p className="mt-2 font-medium">
                {item.method} ·{" "}
                <code>{value(item.selector_or_json_path)}</code>
              </p>
              <p className="mt-1 text-xs text-neutral-500">
                Parser: {item.parser_version}
              </p>
              <pre className="mt-2 max-h-48 overflow-auto whitespace-pre-wrap break-words rounded bg-neutral-50 p-2 font-sans text-xs">
                {value(item.raw_excerpt)}
              </pre>
              <p className="mt-2">
                <ExternalLink href={item.url}>Nguồn gốc</ExternalLink>
              </p>
            </li>
          ))}
        </ul>
      ) : (
        <Empty>Chưa có bằng chứng cho trường {fieldPath}.</Empty>
      )}
      <Pagination
        {...page}
        hasMore={result.data.has_more}
        nextCursor={result.data.next_cursor}
      />
      {onOpenFullTab && (
        <div className="pt-2">
          <Button type="button" variant="outline" onClick={onOpenFullTab}>
            Mở trong tab Bằng chứng
          </Button>
        </div>
      )}
    </div>
  );
}

export function EvidenceDrawer({
  productId,
  fieldPath,
  open,
  onOpenChange,
  onOpenFullTab,
}: {
  productId: string;
  fieldPath: string | null;
  open: boolean;
  onOpenChange: (open: boolean) => void;
  onOpenFullTab?: (fieldPath: string) => void;
}) {
  return (
    <Dialog.Root open={open} onOpenChange={onOpenChange}>
      <Dialog.Portal>
        <Dialog.Overlay className="fixed inset-0 z-40 bg-black/35" />
        <Dialog.Content
          aria-label="Ngăn bằng chứng theo trường"
          className="fixed top-0 right-0 z-50 flex h-full w-full max-w-lg flex-col border-l border-neutral-200 bg-white p-6 shadow-xl"
        >
          <div className="flex items-start justify-between gap-4 border-b border-neutral-200 pb-4">
            <div>
              <Dialog.Title className="text-lg font-semibold">
                Bằng chứng trường dữ liệu
              </Dialog.Title>
              <Dialog.Description className="mt-1 text-sm text-neutral-600">
                Trường: <code>{fieldPath ?? ""}</code>
              </Dialog.Description>
            </div>
            <Dialog.Close asChild>
              <Button
                type="button"
                variant="ghost"
                aria-label="Đóng ngăn bằng chứng"
              >
                ×
              </Button>
            </Dialog.Close>
          </div>
          <div className="mt-4 flex-1 overflow-y-auto pr-1">
            {open && fieldPath && (
              <DrawerBody
                key={fieldPath}
                productId={productId}
                fieldPath={fieldPath}
                onOpenFullTab={
                  onOpenFullTab ? () => onOpenFullTab(fieldPath) : undefined
                }
              />
            )}
          </div>
        </Dialog.Content>
      </Dialog.Portal>
    </Dialog.Root>
  );
}
