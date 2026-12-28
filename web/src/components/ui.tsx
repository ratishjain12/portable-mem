import type { ReactNode } from "react";
import { Link } from "react-router";
import type { Kind } from "../api";
import { fullDate, KIND_LABELS, KINDS, timeAgo } from "../lib/format";

export function cx(...classes: (string | false | null | undefined)[]): string {
  return classes.filter(Boolean).join(" ");
}

export function Card({ children, className }: { children: ReactNode; className?: string }) {
  return (
    <div
      className={cx(
        "rounded-xl border border-zinc-200 bg-white shadow-xs dark:border-zinc-800 dark:bg-zinc-900",
        className,
      )}
    >
      {children}
    </div>
  );
}

export function PageHeader({ title, subtitle, children }: { title: ReactNode; subtitle?: ReactNode; children?: ReactNode }) {
  return (
    <div className="mb-6 flex flex-wrap items-end justify-between gap-4">
      <div>
        <h1 className="text-xl font-semibold tracking-tight">{title}</h1>
        {subtitle && <p className="mt-1 text-sm text-zinc-500 dark:text-zinc-400">{subtitle}</p>}
      </div>
      {children}
    </div>
  );
}

export function SectionTitle({ children, action }: { children: ReactNode; action?: ReactNode }) {
  return (
    <div className="mb-3 flex items-center justify-between">
      <h2 className="text-sm font-medium text-zinc-500 dark:text-zinc-400">{children}</h2>
      {action}
    </div>
  );
}

export function Stat({ label, value, to }: { label: string; value: number | string; to?: string }) {
  const body = (
    <Card className={cx("p-4", to && "transition hover:border-zinc-300 dark:hover:border-zinc-700")}>
      <div className="text-xs font-medium text-zinc-500 dark:text-zinc-400">{label}</div>
      <div className="mt-1 text-2xl font-semibold tabular-nums">{value.toLocaleString()}</div>
    </Card>
  );
  return to ? <Link to={to}>{body}</Link> : body;
}

const KIND_STYLES: Record<Kind, string> = {
  semantic: "bg-sky-50 text-sky-700 ring-sky-600/20 dark:bg-sky-500/10 dark:text-sky-300 dark:ring-sky-400/20",
  episodic: "bg-amber-50 text-amber-700 ring-amber-600/20 dark:bg-amber-500/10 dark:text-amber-300 dark:ring-amber-400/20",
  procedural:
    "bg-violet-50 text-violet-700 ring-violet-600/20 dark:bg-violet-500/10 dark:text-violet-300 dark:ring-violet-400/20",
};

export const KIND_BAR: Record<Kind, string> = {
  semantic: "bg-sky-500",
  episodic: "bg-amber-500",
  procedural: "bg-violet-500",
};

export function KindBadge({ kind }: { kind: Kind }) {
  return (
    <span className={cx("inline-flex items-center rounded-md px-1.5 py-0.5 text-xs font-medium ring-1 ring-inset", KIND_STYLES[kind])}>
      {KIND_LABELS[kind].one}
    </span>
  );
}

export function Chip({ to, children, title }: { to?: string; children: ReactNode; title?: string }) {
  const className =
    "inline-flex max-w-48 items-center gap-1 truncate rounded-md bg-zinc-100 px-1.5 py-0.5 text-xs text-zinc-600 dark:bg-zinc-800 dark:text-zinc-300";
  return to ? (
    <Link to={to} title={title} className={cx(className, "hover:bg-zinc-200 dark:hover:bg-zinc-700")}>
      {children}
    </Link>
  ) : (
    <span title={title} className={className}>
      {children}
    </span>
  );
}

export function Time({ iso }: { iso: string }) {
  return (
    <time dateTime={iso} title={fullDate(iso)} className="whitespace-nowrap">
      {timeAgo(iso)}
    </time>
  );
}

export function KindBar({ kinds }: { kinds: Record<Kind, number> }) {
  const total = Object.values(kinds).reduce((a, b) => a + b, 0);
  if (!total) return <div className="h-1.5 rounded-full bg-zinc-100 dark:bg-zinc-800" />;
  return (
    <div className="flex h-1.5 overflow-hidden rounded-full bg-zinc-100 dark:bg-zinc-800">
      {KINDS.map((k) =>
        kinds[k] ? (
          <div
            key={k}
            className={KIND_BAR[k]}
            style={{ width: `${(kinds[k] / total) * 100}%` }}
            title={`${KIND_LABELS[k].many}: ${kinds[k]}`}
          />
        ) : null,
      )}
    </div>
  );
}

export function Empty({ icon, title, children }: { icon?: ReactNode; title: string; children?: ReactNode }) {
  return (
    <div className="flex flex-col items-center justify-center px-6 py-14 text-center">
      {icon && <div className="mb-3 text-zinc-400">{icon}</div>}
      <div className="text-sm font-medium">{title}</div>
      {children && <div className="mt-1 max-w-sm text-sm text-zinc-500 dark:text-zinc-400">{children}</div>}
    </div>
  );
}

export function ErrorBox({ error }: { error: unknown }) {
  return (
    <div className="rounded-lg border border-red-200 bg-red-50 px-4 py-3 text-sm text-red-700 dark:border-red-900 dark:bg-red-950 dark:text-red-300">
      {error instanceof Error ? error.message : "Something went wrong"}
    </div>
  );
}

export function Skeleton({ className }: { className?: string }) {
  return <div className={cx("animate-pulse rounded-md bg-zinc-200/70 dark:bg-zinc-800", className)} />;
}

export function Button({
  children,
  onClick,
  disabled,
  variant = "default",
}: {
  children: ReactNode;
  onClick?: () => void;
  disabled?: boolean;
  variant?: "default" | "danger" | "ghost";
}) {
  return (
    <button
      type="button"
      onClick={onClick}
      disabled={disabled}
      className={cx(
        "inline-flex items-center gap-1.5 rounded-md px-2.5 py-1.5 text-xs font-medium transition disabled:opacity-50",
        variant === "default" &&
          "border border-zinc-200 bg-white hover:bg-zinc-50 dark:border-zinc-700 dark:bg-zinc-900 dark:hover:bg-zinc-800",
        variant === "danger" && "bg-red-600 text-white hover:bg-red-700",
        variant === "ghost" && "text-zinc-500 hover:bg-zinc-100 hover:text-zinc-900 dark:hover:bg-zinc-800 dark:hover:text-zinc-100",
      )}
    >
      {children}
    </button>
  );
}
