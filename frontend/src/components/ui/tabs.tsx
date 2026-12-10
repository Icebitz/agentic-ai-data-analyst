"use client"

import * as React from "react"
import { cva, type VariantProps } from "class-variance-authority"
import { cn } from "cn"
import { Tabs as TabsPrimitive } from "radix-ui"

function Tabs({
  className,
  orientation = "horizontal",
  ...props
}: React.ComponentProps<typeof TabsPrimitive.Root>) {
  return (
    <TabsPrimitive.Root
      data-slot="tabs"
      data-orientation={orientation}
      className={cn("group/tabs flex gap-2 data-horizontal:flex-col", className)}
      {...props}
    />
  )
}

const tabsListVariants = cva("group/tabs-list inline-flex items-center text-muted-foreground", {
  variants: {
    variant: {
      // Full-width section navigation. The active tab carries a primary underline.
      line: "h-11 w-full justify-start gap-0.5 border-b border-border",
      // Compact switcher for content inside a card (chart / table / SQL).
      segment: "h-8 w-fit gap-0.5 rounded-lg border border-border bg-muted p-0.5 dark:bg-background",
    },
  },
  defaultVariants: {
    variant: "line",
  },
})

function TabsList({
  className,
  variant = "line",
  ...props
}: React.ComponentProps<typeof TabsPrimitive.List> & VariantProps<typeof tabsListVariants>) {
  return (
    <TabsPrimitive.List
      data-slot="tabs-list"
      data-variant={variant}
      className={cn(tabsListVariants({ variant }), className)}
      {...props}
    />
  )
}

function TabsTrigger({ className, ...props }: React.ComponentProps<typeof TabsPrimitive.Trigger>) {
  return (
    <TabsPrimitive.Trigger
      data-slot="tabs-trigger"
      className={cn(
        "relative inline-flex shrink-0 items-center justify-center gap-1.5 font-medium whitespace-nowrap outline-none",
        "disabled:pointer-events-none disabled:opacity-40",
        "[&_svg]:pointer-events-none [&_svg]:shrink-0 [&_svg:not([class*='size-'])]:size-3.5",
        // Line: label on a baseline, selected state is a 2px accent rule.
        "group-data-[variant=line]/tabs-list:h-11 group-data-[variant=line]/tabs-list:rounded-sm group-data-[variant=line]/tabs-list:px-3 group-data-[variant=line]/tabs-list:text-[13px] group-data-[variant=line]/tabs-list:text-muted-foreground",
        "group-data-[variant=line]/tabs-list:hover:text-foreground",
        "group-data-[variant=line]/tabs-list:data-active:text-foreground",
        "group-data-[variant=line]/tabs-list:after:pointer-events-none group-data-[variant=line]/tabs-list:after:absolute group-data-[variant=line]/tabs-list:after:inset-x-2.5 group-data-[variant=line]/tabs-list:after:-bottom-px group-data-[variant=line]/tabs-list:after:z-10 group-data-[variant=line]/tabs-list:after:h-0.5 group-data-[variant=line]/tabs-list:after:rounded-full group-data-[variant=line]/tabs-list:after:bg-primary group-data-[variant=line]/tabs-list:after:opacity-0 group-data-[variant=line]/tabs-list:after:transition-opacity",
        "group-data-[variant=line]/tabs-list:data-active:after:opacity-100",
        // Segment: raised pill. Light uses a white chip on a gray track; dark uses a lighter chip on a dark track.
        "group-data-[variant=segment]/tabs-list:h-7 group-data-[variant=segment]/tabs-list:rounded-md group-data-[variant=segment]/tabs-list:px-2.5 group-data-[variant=segment]/tabs-list:text-xs group-data-[variant=segment]/tabs-list:text-muted-foreground",
        "group-data-[variant=segment]/tabs-list:hover:text-foreground",
        "group-data-[variant=segment]/tabs-list:data-active:bg-background group-data-[variant=segment]/tabs-list:data-active:text-foreground group-data-[variant=segment]/tabs-list:data-active:shadow-sm",
        "dark:group-data-[variant=segment]/tabs-list:data-active:bg-muted dark:group-data-[variant=segment]/tabs-list:data-active:ring-1 dark:group-data-[variant=segment]/tabs-list:data-active:ring-border",
        className,
      )}
      {...props}
    />
  )
}

function TabsContent({ className, ...props }: React.ComponentProps<typeof TabsPrimitive.Content>) {
  return <TabsPrimitive.Content data-slot="tabs-content" className={cn("flex-1 text-sm outline-none", className)} {...props} />
}

export { Tabs, TabsList, TabsTrigger, TabsContent, tabsListVariants }
