import { useQueryClient } from "@tanstack/react-query";
import { useEffect, useRef, useState } from "react";
import { Navigate, Route, Routes, useLocation } from "react-router-dom";
import { useStatus } from "./api/client";
import { Backdrop } from "./components/Backdrop";
import { Sidebar } from "./components/Sidebar";
import { TopBar } from "./components/TopBar";
import { RuntimeStatus } from "./components/RuntimeStatus";
import BiharEligibility from "./routes/BiharEligibility";
import BiharTenders from "./routes/BiharTenders";
import Eligibility from "./routes/Eligibility";
import GailEligibility from "./routes/GailEligibility";
import GailTenders from "./routes/GailTenders";
import Logs from "./routes/Logs";
import Overview from "./routes/Overview";
import ProfilePage from "./routes/CompanyOnboarding";
import Schedule from "./routes/Schedule";
import Tenders from "./routes/Tenders";

/** When a running job finishes, reload every data query so new results appear. */
function useReloadWhenJobsFinish() {
  const status = useStatus();
  const queryClient = useQueryClient();
  const previous = useRef<Set<string>>(new Set());
  useEffect(() => {
    if (!status.data) return;
    const now = new Set(Object.keys(status.data.running));
    const finished = [...previous.current].some((job) => !now.has(job));
    previous.current = now;
    if (finished) queryClient.invalidateQueries({ predicate: (query) => query.queryKey[0] !== "status" });
  }, [status.data, queryClient]);
}

export default function App() {
  const [menuOpen, setMenuOpen] = useState(false);
  const location = useLocation();
  useReloadWhenJobsFinish();
  useEffect(() => setMenuOpen(false), [location.pathname]);

  return (
    <>
      <Backdrop />
      <div className="min-h-screen sm:p-4 lg:p-6">
        <div className="mx-auto flex min-h-screen max-w-[1680px] overflow-clip bg-white/20 shadow-window sm:min-h-[calc(100vh-2rem)] sm:rounded-window sm:border sm:border-white/50 lg:min-h-[calc(100vh-3rem)]">
          <aside className="glass-sidebar hidden w-[240px] shrink-0 border-r border-white/50 lg:block">
            <div className="sticky top-0 h-[calc(100vh-3rem)]">
              <Sidebar />
            </div>
          </aside>
          <div className="flex min-w-0 flex-1 flex-col bg-canvas/95">
            <TopBar onMenu={() => setMenuOpen(true)} />
            <main className="flex-1 px-4 pb-10 pt-3 sm:px-6 lg:px-8">
              <RuntimeStatus />
              <Routes>
                <Route path="/" element={<Overview />} />
                <Route path="/tenders" element={<Tenders />} />
                <Route path="/profile" element={<ProfilePage />} />
                <Route path="/eligibility" element={<Eligibility />} />
                <Route path="/schedule" element={<Schedule />} />
                <Route path="/logs" element={<Logs />} />
                <Route path="/gail/tenders" element={<GailTenders />} />
                <Route path="/gail/eligibility" element={<GailEligibility />} />
                <Route path="/bihar/tenders" element={<BiharTenders />} />
                <Route path="/bihar/eligibility" element={<BiharEligibility />} />
                <Route path="*" element={<Navigate to="/" replace />} />
              </Routes>
            </main>
            <footer className="meta px-4 pb-6 sm:px-6 lg:px-8" style={{ paddingBottom: "max(1.5rem, env(safe-area-inset-bottom, 0px))" }}>
              Local prototype. Keep crawl frequency reasonable and comply with GeM access rules.
            </footer>
          </div>
        </div>
      </div>

      {menuOpen && (
        <div className="fixed inset-0 z-50 lg:hidden">
          <div className="absolute inset-0 animate-fade bg-ink/30" onClick={() => setMenuOpen(false)} />
          <aside className="glass-sidebar absolute inset-y-0 left-0 w-[264px] animate-rise bg-white/80 shadow-window" style={{ paddingTop: "env(safe-area-inset-top, 0px)" }}>
            <Sidebar onNavigate={() => setMenuOpen(false)} />
          </aside>
        </div>
      )}
    </>
  );
}
