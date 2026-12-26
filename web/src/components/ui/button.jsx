import { cn } from "@/lib/utils";

/** shadcn's ghost icon button, at a size that is easy to tap */
export function IconButton({ className, ...props }) {
  return (
    <button
      type="button"
      data-slot="button"
      className={cn(
        "inline-flex size-11 shrink-0 cursor-pointer items-center justify-center rounded-md text-muted-foreground outline-none hover:bg-accent hover:text-foreground focus-visible:ring-2 focus-visible:ring-ring [&_svg]:size-[21px]",
        className
      )}
      {...props}
    />
  );
}
