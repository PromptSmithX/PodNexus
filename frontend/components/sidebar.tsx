"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { Separator } from "@/components/ui/separator";
import { cn } from "@/lib/utils";

const navigation = [
  { group: "Bắt đầu", items: [["/setup", "Thiết lập & Kết nối"]] },
  {
    group: "Nghiên cứu",
    items: [
      ["/", "Tổng quan"],
      ["/products", "Sản phẩm thị trường"],
      ["/opportunities", "Cơ hội sản phẩm"],
      ["/collections", "Bộ sưu tập"],
    ],
  },
  {
    group: "Phát triển",
    items: [
      ["/ideas", "Ý tưởng AI"],
      ["/suppliers", "Catalog phôi"],
      ["/development-runs", "Tiến độ"],
    ],
  },
  { group: "Tiện ích", items: [["/images", "Tạo ảnh"]] },
  {
    group: "Cài đặt",
    items: [
      ["/sources", "Nguồn dữ liệu"],
      ["/crawl-runs", "Lượt thu thập"],
      ["/settings/ai", "Cấu hình AI"],
      ["/settings", "Cài đặt quản trị"],
    ],
  },
];

export function Sidebar() {
  const pathname = usePathname();
  return (
    <aside className="w-full border-b border-neutral-200 bg-neutral-50 p-6 md:min-h-screen md:w-64 md:shrink-0 md:border-r md:border-b-0">
      <Link href="/" className="block text-lg font-semibold tracking-tight">
        POD Intelligence Studio
      </Link>
      <p className="mt-2 text-xs text-neutral-500">
        Nghiên cứu sản phẩm thị trường
      </p>
      <Separator className="my-6" />
      <nav
        aria-label="Điều hướng chính"
        className="flex flex-wrap gap-1 md:flex-col"
      >
        {navigation.map(({ group, items }) => (
          <div key={group} className="flex flex-col gap-1">
            <h2 className="mt-4 px-3 text-xs font-semibold text-neutral-500">
              {group}
            </h2>
            {items.map(([href, title]) => (
              <Link
                key={href}
                href={href}
                title={title}
                aria-current={
                  pathname === href ||
                  (href !== "/" && pathname.startsWith(`${href}/`))
                    ? "page"
                    : undefined
                }
                className={cn(
                  "rounded-md px-3 py-2.5 text-sm text-neutral-600 transition-colors hover:bg-neutral-100 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-neutral-700",
                  (pathname === href ||
                    (href !== "/" && pathname.startsWith(`${href}/`))) &&
                    "bg-neutral-200 font-medium text-neutral-950",
                )}
              >
                {title}
              </Link>
            ))}
          </div>
        ))}
      </nav>
    </aside>
  );
}
