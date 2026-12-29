import "@testing-library/jest-dom/vitest";
import { cleanup } from "@testing-library/react";
import { afterEach, vi } from "vitest";

const router = { push: vi.fn(), replace: vi.fn() };
vi.mock("next/navigation", () => ({
  useRouter: () => router,
  usePathname: () => "/",
  useSearchParams: () => new URLSearchParams(window.location.search),
  useParams: () => ({}),
}));
window.scrollTo = () => {};
afterEach(() => {
  cleanup();
  localStorage.clear();
  router.push.mockClear();
  router.replace.mockClear();
});
Element.prototype.scrollIntoView ??= () => {}; // jsdom has no layout
globalThis.IntersectionObserver ??= class { observe() {} unobserve() {} disconnect() {} takeRecords() { return []; } } as unknown as typeof IntersectionObserver;
