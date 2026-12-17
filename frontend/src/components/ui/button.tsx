// shadcn/ui Button (source form)
import * as React from "react"
import { cva, type VariantProps } from "class-variance-authority"
import { cn } from "@/lib/utils"

const buttonVariants = cva(
  "inline-flex items-center justify-center gap-2 rounded-md text-[15px] font-medium transition-colors focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-ink disabled:opacity-50 cursor-pointer",
  {
    variants: {
      variant: {
        default: "bg-ink text-white hover:bg-ink/85",
        outline: "border border-hair bg-card hover:bg-neutral-soft",
        ghost: "hover:bg-neutral-soft",
      },
      size: { default: "h-10 px-4", sm: "h-9 px-3", lg: "h-11 px-5" },
    },
    defaultVariants: { variant: "outline", size: "default" },
  },
)

export function Button({ className, variant, size, ...props }: React.ComponentProps<"button"> & VariantProps<typeof buttonVariants>) {
  return <button className={cn(buttonVariants({ variant, size }), className)} {...props} />
}
