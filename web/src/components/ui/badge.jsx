import { cva } from "class-variance-authority";
import { cn } from "@/lib/utils";

const badgeVariants = cva("inline-flex w-fit shrink-0 items-center rounded-full border font-medium", {
  variants: {
    variant: {
      stage: "border-transparent bg-(--c)/14 px-2.5 text-[12.5px] leading-6 whitespace-nowrap text-(--c)",
      tag: "tag max-w-full shrink px-2.5 text-[12.5px] leading-[22px] font-normal wrap-anywhere",
    },
  },
});

export function Badge({ className, variant, ...props }) {
  return <span data-slot="badge" className={cn(badgeVariants({ variant }), className)} {...props} />;
}
