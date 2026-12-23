"use client";

import { useState, type ReactNode } from "react";
import { cn } from "@/lib/utils";

export function AdvancedToggle({
  label = "Tùy chọn nâng cao",
  defaultOpen = false,
  className,
  children,
}: {
  label?: string;
  defaultOpen?: boolean;
  className?: string;
  children: ReactNode;
}) {
  const [open, setOpen] = useState(defaultOpen);

  return (
    <div className={cn("space-y-3", className)}>
      <button
        type="button"
        aria-expanded={open}
        onClick={() => setOpen((v) => !v)}
        className="inline-flex items-center gap-1.5 rounded-lg px-2 py-1 text-xs font-medium text-[#5f6672] transition-colors hover:bg-[#f1f3f6] hover:text-[#14181f]"
      >
        <span
          aria-hidden="true"
          className={cn(
            "inline-block text-[10px] transition-transform",
            open && "rotate-90",
          )}
        >
          ▸
        </span>
        {label}
      </button>
      {open && (
        <div className="rounded-xl border border-[#e6e8ec] bg-[#fafbfc] p-4">
          {children}
        </div>
      )}
    </div>
  );
}
