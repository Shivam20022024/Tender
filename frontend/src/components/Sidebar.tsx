import { Building2, CalendarClock, ChevronRight, FileText, Flower2, LayoutGrid, ScanSearch, SquareTerminal, type LucideIcon } from "lucide-react";
import { Link, NavLink } from "react-router-dom";
import { anyRunning, useOverview, useStatus } from "../api/client";
import { initials } from "../lib/format";

interface NavItem {
  to: string;
  label: string;
  icon: LucideIcon;
  end?: boolean;
  badge?: "tenders";
  dot?: "running";
}

const NAV: { group: string; items: NavItem[] }[] = [
  {
    group: "Main",
    items: [
      { to: "/", label: "Overview", icon: LayoutGrid, end: true },
      { to: "/tenders", label: "Tender listings", icon: FileText, badge: "tenders" },
      { to: "/eligibility", label: "Eligibility matching", icon: ScanSearch },
    ],
  },
  {
    group: "GAIL",
    items: [
      { to: "/gail/tenders", label: "GAIL tenders", icon: FileText },
      { to: "/gail/eligibility", label: "GAIL eligibility", icon: ScanSearch },
    ],
  },
  {
    group: "Bihar",
    items: [
      { to: "/bihar/tenders", label: "Bihar tenders", icon: FileText },
      { to: "/bihar/eligibility", label: "Bihar eligibility", icon: ScanSearch },
    ],
  },
  {
    group: "Workspace",
    items: [
      { to: "/profile", label: "Company Profile", icon: Building2 },
      { to: "/schedule", label: "Schedule & keywords", icon: CalendarClock },
    ],
  },
  { group: "Other", items: [{ to: "/logs", label: "Logs & tools", icon: SquareTerminal, dot: "running" }] },
];

export function Sidebar({ onNavigate }: { onNavigate?: () => void }) {
  const overview = useOverview();
  const status = useStatus();
  const tenderCount = overview.data?.tenders.length ?? 0;
  const running = anyRunning(status.data?.running);
  const profile = overview.data?.profileSummary;
  const company = profile?.company_name || "";
  const subline = profile?.contact_email || profile?.head_office || "";

  return (
    <div className="flex h-full flex-col px-4 py-5">
      <Link to="/" onClick={onNavigate} className="mb-7 flex items-center gap-2.5 px-2">
        <Flower2 size={22} strokeWidth={2.2} className="text-ink" />
        <span className="serif-title text-[18px]">Tender Intelligence</span>
      </Link>

      <nav className="flex-1 space-y-5 overflow-y-auto" aria-label="Main navigation">
        {NAV.map((section) => (
          <div key={section.group}>
            <p className="mb-1.5 px-3 text-[11px] font-medium text-muted">{section.group}</p>
            <ul className="space-y-0.5">
              {section.items.map((item) => (
                <li key={item.to}>
                  <NavLink
                    to={item.to}
                    end={item.end}
                    onClick={onNavigate}
                    className={({ isActive }) =>
                      `flex h-10 items-center gap-3 rounded-xl px-3 text-[13px] font-medium transition ${
                        isActive ? "bg-white text-ink shadow-pill" : "text-ink/70 hover:bg-white/50 hover:text-ink"
                      }`
                    }
                  >
                    <item.icon size={16} strokeWidth={1.75} />
                    <span className="flex-1 truncate">{item.label}</span>
                    {item.badge === "tenders" && tenderCount > 0 && (
                      <span className="min-w-[20px] rounded-md bg-ink px-1.5 text-center text-[11px] font-semibold leading-5 text-white">{tenderCount}</span>
                    )}
                    {item.dot === "running" && running && <span className="h-2 w-2 rounded-full bg-purple" aria-label="A job is running" />}
                  </NavLink>
                </li>
              ))}
            </ul>
          </div>
        ))}
      </nav>

      <Link to="/profile" onClick={onNavigate} className="mt-5 flex items-center gap-3 rounded-2xl border border-white/70 bg-white/70 p-3 shadow-pill transition hover:bg-white">
        <span className="inline-flex h-9 w-9 shrink-0 items-center justify-center rounded-full bg-gradient-to-br from-purple to-[#f5c843] text-[12px] font-semibold text-white">
          {company ? initials(company) : "?"}
        </span>
        <span className="min-w-0 flex-1">
          <span className="block truncate text-[13px] font-medium">{company || "No company profile"}</span>
          <span className="meta block truncate">{company ? subline || "Company Profile" : "Save your profile"}</span>
        </span>
        <ChevronRight size={14} className="shrink-0 text-muted" />
      </Link>
    </div>
  );
}
