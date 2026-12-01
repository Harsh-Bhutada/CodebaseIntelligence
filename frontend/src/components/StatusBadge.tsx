import type { ReactNode } from "react";

export type BadgeTone = "neutral" | "accent" | "success" | "warning" | "error";

export interface StatusBadgeProps {
  label: string;
  tone?: BadgeTone;
  icon?: ReactNode;
  testId?: string;
}

/** Accessible text-first pill indicator using both label text and semantic color token. */
export function StatusBadge({
  label,
  tone = "neutral",
  icon,
  testId,
}: StatusBadgeProps) {
  return (
    <span className={`status-badge status-badge--${tone}`} data-testid={testId}>
      {icon && (
        <span className="status-badge__icon" aria-hidden="true">
          {icon}
        </span>
      )}
      <span>{label}</span>
    </span>
  );
}
