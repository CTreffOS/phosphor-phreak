import { Button as ButtonPrimitive } from "@base-ui/react/button";
import { cva, type VariantProps } from "class-variance-authority";
import { cn } from "cn";

const buttonVariants = cva(
  "min-h-10 cursor-pointer rounded-[3px] border border-solid border-border px-3 py-1.5 enabled:hover:bg-primary enabled:hover:text-primary-foreground disabled:cursor-default disabled:bg-control disabled:text-muted-foreground disabled:opacity-75",
  {
    variants: {
      variant: {
        default: "bg-primary font-bold text-primary-foreground",
        outline: "bg-control text-foreground",
        notice: "border-mast bg-transparent text-mast",
      },
    },
  },
);

function Button({
  className,
  variant = "outline",
  ...props
}: ButtonPrimitive.Props & VariantProps<typeof buttonVariants>) {
  return (
    <ButtonPrimitive
      data-slot="button"
      data-variant={variant}
      className={cn(buttonVariants({ variant }), className)}
      {...props}
    />
  );
}

export { Button };
