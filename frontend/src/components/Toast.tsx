import { CheckCircle2, Info, X, XCircle } from "lucide-react";
import { createContext, useCallback, useContext, useMemo, useState, type ReactNode } from "react";

type Tone = "success" | "error" | "info";
interface ToastItem {
  id: number;
  tone: Tone;
  title: string;
  body?: string;
}
interface ToastApi {
  push: (toast: Omit<ToastItem, "id">) => void;
}

const ToastContext = createContext<ToastApi | null>(null);
let nextId = 1;

const STYLES: Record<Tone, { box: string; icon: typeof Info }> = {
  success: { box: "bg-lime-pale text-lime-ink border-lime/40", icon: CheckCircle2 },
  error: { box: "bg-danger-pale text-danger-ink border-danger-ink/15", icon: XCircle },
  info: { box: "bg-white text-ink border-hairline", icon: Info },
};

export function ToastProvider({ children }: { children: ReactNode }) {
  const [toasts, setToasts] = useState<ToastItem[]>([]);
  const dismiss = useCallback((id: number) => setToasts((list) => list.filter((toast) => toast.id !== id)), []);
  const push = useCallback(
    (toast: Omit<ToastItem, "id">) => {
      const id = nextId++;
      setToasts((list) => [...list.slice(-3), { ...toast, id }]);
      window.setTimeout(() => dismiss(id), 6000);
    },
    [dismiss],
  );
  const api = useMemo(() => ({ push }), [push]);

  return (
    <ToastContext.Provider value={api}>
      {children}
      <div
        className="pointer-events-none fixed inset-x-4 bottom-4 z-[60] flex flex-col items-end gap-2 sm:left-auto sm:right-6"
        style={{ paddingBottom: "env(safe-area-inset-bottom, 0px)" }}
        aria-live="polite"
      >
        {toasts.map((toast) => {
          const { box, icon: Icon } = STYLES[toast.tone];
          return (
            <div
              key={toast.id}
              role={toast.tone === "error" ? "alert" : "status"}
              className={`pointer-events-auto flex w-full max-w-sm animate-rise items-start gap-2.5 rounded-2xl border px-4 py-3 shadow-lift ${box}`}
            >
              <Icon size={16} className="mt-0.5 shrink-0" />
              <div className="min-w-0 flex-1 text-[13px]">
                <p className="font-medium">{toast.title}</p>
                {toast.body && <p className="mt-0.5 opacity-80">{toast.body}</p>}
              </div>
              <button type="button" onClick={() => dismiss(toast.id)} className="opacity-60 hover:opacity-100" aria-label="Dismiss">
                <X size={14} />
              </button>
            </div>
          );
        })}
      </div>
    </ToastContext.Provider>
  );
}

export function useToast(): ToastApi {
  const api = useContext(ToastContext);
  if (!api) throw new Error("useToast must be used inside ToastProvider");
  return api;
}
