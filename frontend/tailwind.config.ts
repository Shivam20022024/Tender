import type { Config } from "tailwindcss";

// Colours are defined once in src/styles/tokens.css; channel variables let
// Tailwind opacity modifiers (e.g. ring-purple/20) work.
const channel = (name: string) => `rgb(var(--c-${name}) / <alpha-value>)`;

export default {
  content: ["./index.html", "./src/**/*.{ts,tsx}"],
  theme: {
    extend: {
      colors: {
        purple: { DEFAULT: channel("purple"), pale: "var(--purple-pale)", ink: "var(--purple-ink)" },
        lime: { DEFAULT: channel("lime"), pale: "var(--lime-pale)", ink: "var(--lime-ink)" },
        amber: { pale: "var(--amber-pale)", ink: "var(--amber-ink)" },
        danger: { pale: "var(--danger-pale)", ink: "var(--danger-ink)" },
        yellow: channel("yellow"),
        ink: channel("ink"),
        muted: channel("muted"),
        hairline: "var(--hairline)",
        thead: "var(--thead)",
        canvas: channel("canvas"),
        field: "var(--field)",
      },
      fontFamily: {
        serif: ['"Source Serif 4"', "Georgia", '"Times New Roman"', "serif"],
        sans: ["Inter", "ui-sans-serif", "system-ui", "-apple-system", '"Segoe UI"', "sans-serif"],
        mono: ['"SF Mono"', "ui-monospace", "Menlo", "Consolas", "monospace"],
      },
      borderRadius: { card: "20px", window: "24px", field: "12px" },
      boxShadow: {
        card: "0 1px 2px rgba(12,12,18,0.04), 0 8px 24px -12px rgba(12,12,18,0.08)",
        lift: "0 2px 4px rgba(12,12,18,0.05), 0 18px 36px -16px rgba(12,12,18,0.18)",
        pill: "0 1px 2px rgba(12,12,18,0.06), 0 4px 12px -6px rgba(12,12,18,0.14)",
        window: "0 40px 80px -30px rgba(40,22,6,0.55), 0 10px 30px -10px rgba(40,22,6,0.25)",
      },
      keyframes: {
        fade: { from: { opacity: "0" }, to: { opacity: "1" } },
        "slide-in": { from: { transform: "translateX(28px)", opacity: "0" }, to: { transform: "translateX(0)", opacity: "1" } },
        rise: { from: { transform: "translateY(8px)", opacity: "0" }, to: { transform: "translateY(0)", opacity: "1" } },
      },
      animation: {
        fade: "fade 160ms ease-out",
        "slide-in": "slide-in 200ms ease-out",
        rise: "rise 180ms ease-out",
      },
    },
  },
  plugins: [],
} satisfies Config;
