import type { Metadata } from "next";
import { Sidebar } from "@/components/sidebar";
import "./globals.css";

export const metadata: Metadata = {
  title: "POD Intelligence Studio",
  description: "Công cụ nghiên cứu sản phẩm thị trường — giai đoạn nền tảng",
};

export default function RootLayout({ children }: Readonly<{ children: React.ReactNode }>) {
  return (
    <html lang="vi">
      <body>
        <a href="#main" className="sr-only focus:not-sr-only focus:absolute focus:z-10 focus:bg-white focus:p-4">Đến nội dung chính</a>
        <div className="min-h-screen md:flex">
          <Sidebar />
          <main id="main" className="min-w-0 flex-1 p-6 md:p-10">{children}</main>
        </div>
      </body>
    </html>
  );
}
