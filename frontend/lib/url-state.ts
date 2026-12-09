"use client";
import { usePathname, useRouter, useSearchParams } from "next/navigation";

export function useUrlState() {
  const params = useSearchParams();
  const router = useRouter();
  const pathname = usePathname();
  const set = (changes: Record<string, string | null>, resetPage = true) => {
    const next = new URLSearchParams(params.toString());
    if (resetPage) {
      next.delete("cursor");
      next.delete("prev");
    }
    Object.entries(changes).forEach(([key, value]) => {
      if (value) next.set(key, value);
      else next.delete(key);
    });
    router.push(`${pathname}${next.size ? `?${next}` : ""}`, { scroll: false });
  };
  const cursor = params.get("cursor");
  let stack: (string | null)[] = [];
  try {
    const value: unknown = JSON.parse(params.get("prev") ?? "[]");
    if (
      Array.isArray(value) &&
      value.every((v) => v === null || typeof v === "string")
    )
      stack = value;
  } catch {
    /* A manually edited URL starts a new cursor stack. */
  }
  return {
    params,
    set,
    cursor,
    canPrevious: stack.length > 0,
    next: (nextCursor: string) =>
      set(
        { cursor: nextCursor, prev: JSON.stringify([...stack, cursor]) },
        false,
      ),
    previous: () => {
      const previous = [...stack];
      const old = previous.pop();
      set(
        {
          cursor: old ?? null,
          prev: previous.length ? JSON.stringify(previous) : null,
        },
        false,
      );
    },
  };
}
