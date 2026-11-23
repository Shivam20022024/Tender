import type { LucideIcon } from "lucide-react";
import type { ReactNode } from "react";

interface CardProps {
  title?: ReactNode;
  icon?: LucideIcon;
  actions?: ReactNode;
  children?: ReactNode;
  className?: string;
  bodyClassName?: string;
  hover?: boolean;
}

export function Card({ title, icon: Icon, actions, children, className = "", bodyClassName = "", hover = true }: CardProps) {
  return (
    <section className={`card ${hover ? "card-hover" : ""} min-w-0 p-5 sm:p-6 ${className}`}>
      {(title || actions) && (
        <header className="mb-4 flex flex-wrap items-center justify-between gap-3">
          {title && (
            <h2 className="serif-title flex min-w-0 items-center gap-2.5 text-[18px]">
              {Icon && (
                <span className="icon-square">
                  <Icon size={14} strokeWidth={1.75} />
                </span>
              )}
              <span className="truncate">{title}</span>
            </h2>
          )}
          {actions && <div className="flex flex-wrap items-center gap-2">{actions}</div>}
        </header>
      )}
      <div className={bodyClassName}>{children}</div>
    </section>
  );
}
