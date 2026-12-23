import * as React from "react";
import { cva, type VariantProps } from "class-variance-authority";
import { cn } from "@/lib/utils";

const buttonVariants = cva(
  "inline-flex items-center justify-center gap-2 rounded-lg text-sm font-medium transition-colors disabled:pointer-events-none disabled:opacity-50",
  {
    variants: {
      variant: {
        default: "bg-[#4f46e5] text-white shadow-sm hover:bg-[#4338ca]",
        outline:
          "border border-[#e6e8ec] bg-white text-[#14181f] shadow-xs hover:bg-[#f1f3f6]",
        ghost: "text-[#5f6672] hover:bg-[#f1f3f6] hover:text-[#14181f]",
        destructive: "bg-red-600 text-white shadow-sm hover:bg-red-700",
      },
      size: { default: "px-4 py-2", sm: "px-3 py-1.5 text-xs" },
    },
    defaultVariants: { variant: "default", size: "default" },
  },
);
export function Button({
  className,
  variant,
  size,
  type = "button",
  ...props
}: React.ComponentProps<"button"> & VariantProps<typeof buttonVariants>) {
  return (
    <button
      type={type}
      data-slot="button"
      className={cn(buttonVariants({ variant, size, className }))}
      {...props}
    />
  );
}
