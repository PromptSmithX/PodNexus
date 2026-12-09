"use client";
import { useState } from "react";
export function useLocalCursor() {
  const [state, setState] = useState<{
    cursor: string | null;
    stack: (string | null)[];
  }>({ cursor: null, stack: [] });
  return {
    cursor: state.cursor,
    canPrevious: state.stack.length > 0,
    next: (cursor: string) =>
      setState((old) => ({ cursor, stack: [...old.stack, old.cursor] })),
    previous: () =>
      setState((old) => ({
        cursor: old.stack.at(-1) ?? null,
        stack: old.stack.slice(0, -1),
      })),
  };
}
