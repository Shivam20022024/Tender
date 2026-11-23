import type { LucideIcon } from "lucide-react";
import type { ReactNode } from "react";

export function Kpi({ label, value, icon: Icon, extra }: { label: string; value: ReactNode; icon?: LucideIcon; extra?: ReactNode }) {
  return (
    <div className="card card-hover flex min-h-[112px] min-w-0 flex-col justify-between p-5">
      <div className="flex items-center justify-between gap-2">
        <span className="meta font-medium">{label}</span>
        {Icon && (
          <span className="icon-square h-6 w-6">
            <Icon size={12} strokeWidth={1.75} />
          </span>
        )}
      </div>
      <div className="mt-3 min-w-0">
        <div className="serif-title truncate text-[28px] leading-tight">{value}</div>
        {extra && <div className="meta mt-1 truncate">{extra}</div>}
      </div>
    </div>
  );
}
