import { useSyncExternalStore } from "react";
import { vi } from "vitest";
let entries = ["/products"];
let index = 0;
const listeners = new Set<() => void>();
const snapshot = () => entries[index];
const subscribe = (listener: () => void) => {
  listeners.add(listener);
  return () => {
    listeners.delete(listener);
  };
};
const publish = () => listeners.forEach((listener) => listener());
export const push = vi.fn((href: string) => {
  entries = [...entries.slice(0, index + 1), href];
  index++;
  publish();
});
export function navigate(href: string) {
  entries = [href];
  index = 0;
  push.mockClear();
  publish();
}
export function back() {
  if (index > 0) {
    index--;
    publish();
  }
}
export function location() {
  return new URL(snapshot(), "http://localhost");
}
export const navigation = {
  usePathname: () =>
    new URL(useSyncExternalStore(subscribe, snapshot), "http://localhost")
      .pathname,
  useSearchParams: () =>
    new URL(useSyncExternalStore(subscribe, snapshot), "http://localhost")
      .searchParams,
  useRouter: () => ({ push, back }),
};
