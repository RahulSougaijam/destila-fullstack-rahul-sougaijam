// shadcn/ui Badge (source form), coloured only by the shared score bands
import * as React from "react"
import { cn } from "@/lib/utils"
import { BAND_CLASS, band, pct } from "@/lib/format"

export function Badge({ className, ...props }: React.ComponentProps<"span">) {
  return <span className={cn("inline-flex items-center rounded-md px-2 py-0.5 text-[14px] font-medium", className)} {...props} />
}

/** A percentage that always carries its band colour AND its number. */
export function ScoreBadge({ share, className }: { share: number; className?: string }) {
  const b = BAND_CLASS[band(share)]
  return <Badge className={cn(b.soft, b.text, "tabular", className)}>{pct(share)}</Badge>
}
