import { useQueryClient } from "@tanstack/react-query";
import { ArrowUpRight, Menu as MenuIcon, RefreshCw, Search, X } from "lucide-react";
import { useEffect, useState } from "react";
import { useLocation, useNavigate } from "react-router-dom";
import { useSearch } from "../context/SearchContext";
import { RunButton } from "./RunButton";

const isMac = typeof navigator !== "undefined" && /Mac|iPhone|iPad/.test(navigator.platform || navigator.userAgent);

export function TopBar({ onMenu }: { onMenu: () => void }) {
  const { query, setQuery, inputRef } = useSearch();
  const navigate = useNavigate();
  const location = useLocation();
  const queryClient = useQueryClient();
  const [refreshing, setRefreshing] = useState(false);

  useEffect(() => {
    const onKey = (event: KeyboardEvent) => {
      if ((event.metaKey || event.ctrlKey) && event.key.toLowerCase() === "k") {
        event.preventDefault();
        inputRef.current?.focus();
        inputRef.current?.select();
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [inputRef]);

  // The search filters tenders, so typing elsewhere jumps to the listings.
  const onSearch = (value: string) => {
    setQuery(value);
    if (value && location.pathname !== "/" && location.pathname !== "/tenders") navigate("/tenders");
  };

  const refresh = async () => {
    setRefreshing(true);
    await queryClient.invalidateQueries();
    setRefreshing(false);
  };

  return (
    <div
      className="sticky z-30 flex items-center gap-2 bg-canvas/85 px-4 py-3 backdrop-blur-md sm:gap-3 sm:px-6 lg:px-8"
      style={{ top: "env(safe-area-inset-top, 0px)" }}
    >
      <button type="button" className="pill-secondary h-10 w-10 shrink-0 px-0 lg:hidden" onClick={onMenu} aria-label="Open navigation">
        <MenuIcon size={16} />
      </button>
      <label className="relative min-w-0 flex-1 sm:max-w-md">
        <span className="sr-only">Search tenders</span>
        <Search size={15} className="pointer-events-none absolute left-3.5 top-1/2 -translate-y-1/2 text-muted" />
        <input
          ref={inputRef}
          type="search"
          value={query}
          onChange={(event) => onSearch(event.target.value)}
          onKeyDown={(event) => {
            if (event.key === "Enter" && location.pathname !== "/tenders") navigate("/tenders");
            if (event.key === "Escape") onSearch("");
          }}
          placeholder="Search bids…"
          className="h-10 w-full rounded-full border border-hairline bg-white pl-10 pr-16 text-[13px] shadow-[0_1px_2px_rgba(12,12,18,0.04)] placeholder:text-muted/70 focus:border-purple/40 focus:outline-none focus:ring-4 focus:ring-purple/15 [&::-webkit-search-cancel-button]:hidden"
        />
        {query ? (
          <button type="button" onClick={() => onSearch("")} className="absolute right-3 top-1/2 -translate-y-1/2 text-muted hover:text-ink" aria-label="Clear search">
            <X size={14} />
          </button>
        ) : (
          <kbd className="pointer-events-none absolute right-3 top-1/2 hidden -translate-y-1/2 rounded-md bg-thead px-1.5 py-0.5 font-sans text-[11px] text-muted sm:block">
            {isMac ? "⌘ K" : "Ctrl K"}
          </kbd>
        )}
      </label>
      <div className="ml-auto flex shrink-0 items-center gap-2">
        <button type="button" className="pill-secondary px-3 sm:px-4" onClick={refresh} aria-label="Refresh data">
          <RefreshCw size={14} className={refreshing ? "animate-spin" : ""} />
          <span className="hidden sm:inline">Refresh</span>
        </button>
        <RunButton job="crawler" label="Run crawler" trailing={ArrowUpRight} />
      </div>
    </div>
  );
}
