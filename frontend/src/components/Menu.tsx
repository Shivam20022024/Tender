import { Check, type LucideIcon } from "lucide-react";
import { useEffect, useRef, useState } from "react";

interface MenuProps<V extends string> {
  label: string;
  icon: LucideIcon;
  options: { value: V; label: string }[];
  value: V;
  defaultValue: V;
  onChange: (value: V) => void;
}

/** Small "Sort ⇅" / "Filter ≡" pill with a single-choice dropdown. */
export function Menu<V extends string>({ label, icon: Icon, options, value, defaultValue, onChange }: MenuProps<V>) {
  const [open, setOpen] = useState(false);
  const ref = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (!open) return;
    const onDown = (event: MouseEvent) => {
      if (!ref.current?.contains(event.target as Node)) setOpen(false);
    };
    const onKey = (event: KeyboardEvent) => {
      if (event.key === "Escape") setOpen(false);
    };
    document.addEventListener("mousedown", onDown);
    document.addEventListener("keydown", onKey);
    return () => {
      document.removeEventListener("mousedown", onDown);
      document.removeEventListener("keydown", onKey);
    };
  }, [open]);

  return (
    <div ref={ref} className="relative">
      <button type="button" className="pill-secondary pill-sm" aria-haspopup="menu" aria-expanded={open} onClick={() => setOpen((state) => !state)}>
        {label}
        <Icon size={13} />
        {value !== defaultValue && <span className="h-1.5 w-1.5 rounded-full bg-purple" aria-label="active" />}
      </button>
      {open && (
        <div role="menu" className="absolute right-0 z-20 mt-1.5 min-w-[190px] animate-rise rounded-2xl border border-hairline bg-white p-1.5 shadow-lift">
          {options.map((option) => (
            <button
              key={option.value}
              type="button"
              role="menuitemradio"
              aria-checked={option.value === value}
              onClick={() => {
                onChange(option.value);
                setOpen(false);
              }}
              className={`flex w-full items-center justify-between gap-3 rounded-xl px-3 py-2 text-left text-[13px] hover:bg-canvas ${option.value === value ? "font-medium" : "text-ink/80"}`}
            >
              {option.label}
              {option.value === value && <Check size={13} className="text-purple" />}
            </button>
          ))}
        </div>
      )}
    </div>
  );
}
