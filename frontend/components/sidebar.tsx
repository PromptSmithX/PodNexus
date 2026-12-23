"use client";

import { useState } from "react";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { cn } from "@/lib/utils";

const primaryItems: ReadonlyArray<readonly [string, string]> = [
  ["/", "Tổng quan"],
  ["/personalize", "Ghép mặt"],
  ["/images", "Tạo ảnh"],
  ["/products", "Sản phẩm"],
  ["/ideas", "Ý tưởng AI"],
];

const advancedGroups: ReadonlyArray<{
  group: string;
  items: ReadonlyArray<readonly [string, string]>;
}> = [
  {
    group: "Nghiên cứu & Phôi",
    items: [
      ["/opportunities", "Cơ hội sản phẩm"],
      ["/collections", "Bộ sưu tập"],
      ["/suppliers", "Catalog phôi"],
      ["/development-runs", "Tiến độ"],
    ],
  },
  {
    group: "Hệ thống",
    items: [
      ["/setup", "Thiết lập & Kết nối"],
      ["/sources", "Nguồn dữ liệu"],
      ["/crawl-runs", "Lượt thu thập"],
      ["/settings/ai", "Cấu hình AI"],
      ["/settings", "Cài đặt quản trị"],
    ],
  },
];

function isActive(pathname: string, href: string) {
  return (
    pathname === href || (href !== "/" && pathname.startsWith(`${href}/`))
  );
}

export function Sidebar() {
  const pathname = usePathname();
  const inAdvanced = advancedGroups.some((g) =>
    g.items.some(([href]) => isActive(pathname, href)),
  );
  const [advancedOpen, setAdvancedOpen] = useState(inAdvanced);

  return (
    <aside className="w-full border-b border-[#e6e8ec] bg-white px-5 py-6 md:min-h-screen md:w-60 md:shrink-0 md:border-r md:border-b-0">
      <Link
        href="/"
        className="flex items-center gap-2.5 text-[15px] font-bold tracking-tight text-[#14181f]"
      >
        <span
          aria-hidden="true"
          className="flex h-8 w-8 items-center justify-center rounded-xl bg-[#4f46e5] text-xs font-bold text-white shadow-sm"
        >
          PS
        </span>
        POD Studio
      </Link>

      <nav
        aria-label="Điều hướng chính"
        className="mt-7 flex flex-wrap gap-1 md:flex-col"
      >
        {primaryItems.map(([href, title]) => {
          const active = isActive(pathname, href);
          return (
            <Link
              key={href}
              href={href}
              title={title}
              aria-current={active ? "page" : undefined}
              className={cn(
                "rounded-lg px-3 py-2.5 text-sm font-medium transition-colors",
                active
                  ? "bg-[#eef2ff] text-[#4f46e5]"
                  : "text-[#4b5563] hover:bg-[#f1f3f6] hover:text-[#14181f]",
              )}
            >
              {title}
            </Link>
          );
        })}

        <div className="mt-4 w-full border-t border-[#e6e8ec] pt-4">
          <button
            type="button"
            aria-expanded={advancedOpen}
            onClick={() => setAdvancedOpen((v) => !v)}
            className="flex w-full items-center justify-between rounded-lg px-3 py-2 text-xs font-semibold text-[#5f6672] transition-colors hover:bg-[#f1f3f6] hover:text-[#14181f]"
          >
            <span>Nâng cao & Cài đặt</span>
            <span
              aria-hidden="true"
              className={cn(
                "text-[10px] transition-transform",
                advancedOpen && "rotate-90",
              )}
            >
              ▸
            </span>
          </button>

          {advancedOpen && (
            <div className="mt-2 space-y-4">
              {advancedGroups.map(({ group, items }) => (
                <div key={group} className="flex flex-col gap-0.5">
                  <h2 className="px-3 pb-1 text-[11px] font-medium text-[#8a93a2]">
                    {group}
                  </h2>
                  {items.map(([href, title]) => {
                    const active = isActive(pathname, href);
                    return (
                      <Link
                        key={href}
                        href={href}
                        title={title}
                        aria-current={active ? "page" : undefined}
                        className={cn(
                          "rounded-lg px-3 py-2 text-[13px] transition-colors",
                          active
                            ? "bg-[#eef2ff] font-medium text-[#4f46e5]"
                            : "text-[#5f6672] hover:bg-[#f1f3f6] hover:text-[#14181f]",
                        )}
                      >
                        {title}
                      </Link>
                    );
                  })}
                </div>
              ))}
            </div>
          )}
        </div>
      </nav>
    </aside>
  );
}
