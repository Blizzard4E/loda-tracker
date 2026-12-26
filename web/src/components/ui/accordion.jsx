import { ChevronDownIcon } from "lucide-react";
import { Accordion as AccordionPrimitive } from "radix-ui";
import { cn } from "@/lib/utils";

export function Accordion(props) {
  return <AccordionPrimitive.Root data-slot="accordion" {...props} />;
}

export function AccordionItem({ className, ...props }) {
  return <AccordionPrimitive.Item data-slot="accordion-item" className={cn("group border-b last:border-b-0", className)} {...props} />;
}

export function AccordionTrigger({ className, children, ...props }) {
  return (
    <AccordionPrimitive.Header asChild>
      <h2>
        <AccordionPrimitive.Trigger
          data-slot="accordion-trigger"
          className={cn(
            "grid w-full cursor-pointer grid-cols-[1fr_auto_1rem] items-center gap-x-3 gap-y-0.5 text-left outline-none focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-inset",
            className
          )}
          {...props}
        >
          {children}
        </AccordionPrimitive.Trigger>
      </h2>
    </AccordionPrimitive.Header>
  );
}

export function AccordionChevron() {
  return <ChevronDownIcon aria-hidden className="size-4 text-muted-foreground transition-transform duration-150 group-data-[state=open]:rotate-180" />;
}

export function AccordionContent({ className, children, ...props }) {
  return (
    <AccordionPrimitive.Content data-slot="accordion-content" className={cn("text-sm", className)} {...props}>
      {children}
    </AccordionPrimitive.Content>
  );
}
