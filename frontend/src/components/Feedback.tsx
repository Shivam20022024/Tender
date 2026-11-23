import { AlertTriangle, CheckCircle2, Inbox, Info, XCircle, type LucideIcon } from "lucide-react";
import type { ReactNode } from "react";

type CalloutTone = "info" | "warn" | "error" | "success";

const CALLOUT: Record<CalloutTone, { box: string; icon: LucideIcon }> = {
  info: { box: "bg-white/80 border-hairline text-ink", icon: Info },
  warn: { box: "bg-amber-pale border-amber-ink/10 text-amber-ink", icon: AlertTriangle },
  error: { box: "bg-danger-pale border-danger-ink/10 text-danger-ink", icon: XCircle },
  success: { box: "bg-lime-pale border-lime/40 text-lime-ink", icon: CheckCircle2 },
};

export function Callout({ tone = "info", children, className = "" }: { tone?: CalloutTone; children: ReactNode; className?: string }) {
  const { box, icon: Icon } = CALLOUT[tone];
  return (
    <div className={`flex items-start gap-2.5 rounded-2xl border px-4 py-3 text-[13px] ${box} ${className}`} role={tone === "error" ? "alert" : undefined}>
      <Icon size={16} className="mt-0.5 shrink-0" />
      <div className="min-w-0 flex-1 break-words">{children}</div>
    </div>
  );
}

export function EmptyState({ icon: Icon = Inbox, title, children, action }: { icon?: LucideIcon; title: ReactNode; children?: ReactNode; action?: ReactNode }) {
  return (
    <div className="flex flex-col items-center justify-center rounded-2xl border border-dashed border-black/10 bg-canvas/70 px-6 py-10 text-center">
      <span className="mb-3 inline-flex h-10 w-10 items-center justify-center rounded-xl border border-hairline bg-white">
        <Icon size={18} strokeWidth={1.75} />
      </span>
      <p className="font-serif text-[16px] font-medium">{title}</p>
      {children && <div className="meta mt-1 max-w-md">{children}</div>}
      {action && <div className="mt-4">{action}</div>}
    </div>
  );
}

export function PageHeader({ title, subtitle, actions }: { title: ReactNode; subtitle?: ReactNode; actions?: ReactNode }) {
  return (
    <div className="mb-6 flex flex-wrap items-end justify-between gap-4">
      <div className="min-w-0">
        <h1 className="serif-title text-[28px] leading-tight sm:text-[32px]">{title}</h1>
        {subtitle && <p className="mt-1 text-[14px] text-muted">{subtitle}</p>}
      </div>
      {actions && <div className="flex flex-wrap items-center gap-2">{actions}</div>}
    </div>
  );
}

export function Warnings({ warnings }: { warnings?: string[] }) {
  if (!warnings?.length) return null;
  return (
    <div className="mb-4 space-y-2">
      {[...new Set(warnings)].map((warning) => (
        <Callout key={warning} tone="warn">
          {warning}
        </Callout>
      ))}
    </div>
  );
}

export function SkeletonBlock({ className = "" }: { className?: string }) {
  return <div className={`skeleton ${className}`} />;
}
