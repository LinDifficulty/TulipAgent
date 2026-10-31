"use client";

import { Minus, Plus } from "lucide-react";

interface QuantityStepperProps {
  value: number;
  onChange: (next: number) => void;
  min?: number;
  max?: number;
  disabled?: boolean;
  size?: "sm" | "md";
}

export function QuantityStepper({
  value,
  onChange,
  min = 1,
  max = 99,
  disabled = false,
  size = "md",
}: QuantityStepperProps) {
  const buttonClass =
    size === "sm" ? "h-7 w-7" : "h-8 w-8";

  return (
    <div className="inline-flex items-center rounded-lg border border-border bg-background overflow-hidden">
      <button
        type="button"
        onClick={() => onChange(Math.max(min, value - 1))}
        disabled={disabled || value <= min}
        aria-label="减少数量"
        className={`${buttonClass} flex items-center justify-center text-muted-foreground transition-colors hover:bg-muted hover:text-foreground disabled:opacity-30 disabled:pointer-events-none`}
      >
        <Minus className="h-3.5 w-3.5" />
      </button>
      <span
        className={`min-w-[30px] text-center text-sm font-semibold tabular-nums text-foreground ${
          disabled ? "opacity-50" : ""
        }`}
      >
        {value}
      </span>
      <button
        type="button"
        onClick={() => onChange(Math.min(max, value + 1))}
        disabled={disabled || value >= max}
        aria-label="增加数量"
        className={`${buttonClass} flex items-center justify-center text-muted-foreground transition-colors hover:bg-muted hover:text-foreground disabled:opacity-30 disabled:pointer-events-none`}
      >
        <Plus className="h-3.5 w-3.5" />
      </button>
    </div>
  );
}
