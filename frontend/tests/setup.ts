import "@testing-library/jest-dom/vitest";
import { afterEach, beforeEach, vi } from "vitest";
import { cleanup } from "@testing-library/react";

export const fetchMock = vi.fn<typeof fetch>();
vi.stubGlobal("fetch", fetchMock);
vi.mock("next/navigation", async () => ({
  ...(await import("./navigation")).navigation,
}));
beforeEach(() => {
  fetchMock.mockReset().mockImplementation(async () => {
    throw new Error(
      "Unexpected HTTP request; real network is forbidden in tests",
    );
  });
  localStorage.clear();
});
afterEach(() => {
  cleanup();
  vi.useRealTimers();
});
