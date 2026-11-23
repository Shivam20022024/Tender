/** Desert-sunset scenery behind the app window (CSS sky + SVG dunes, or public/bg.jpg if present). */
export function Backdrop() {
  if (__HAS_BG_PHOTO__) {
    return (
      <div className="backdrop" aria-hidden="true">
        <div className="backdrop-photo" />
      </div>
    );
  }
  return (
    <div className="backdrop" aria-hidden="true">
      <svg className="absolute inset-x-0 bottom-0 h-[48vh] w-full" viewBox="0 0 1440 400" preserveAspectRatio="none">
        <defs>
          <linearGradient id="dune-far" x1="0" y1="0" x2="0" y2="1">
            <stop offset="0" stopColor="#d4ad84" />
            <stop offset="1" stopColor="#b89272" />
          </linearGradient>
          <linearGradient id="dune-mid" x1="0" y1="0" x2="0" y2="1">
            <stop offset="0" stopColor="#d9b48a" />
            <stop offset="1" stopColor="#b38f6f" />
          </linearGradient>
          <linearGradient id="dune-near" x1="0" y1="0" x2="0" y2="1">
            <stop offset="0" stopColor="#a8876a" />
            <stop offset="1" stopColor="#7f6553" />
          </linearGradient>
        </defs>
        <path d="M0 205 C 220 150 430 160 650 205 C 870 250 1090 168 1440 188 L1440 400 L0 400Z" fill="url(#dune-far)" opacity="0.8" />
        <path d="M0 288 C 260 228 520 258 770 298 C 1010 338 1230 268 1440 278 L1440 400 L0 400Z" fill="url(#dune-mid)" />
        <path d="M0 360 C 300 318 610 338 910 370 C 1130 394 1300 358 1440 348 L1440 400 L0 400Z" fill="url(#dune-near)" />
      </svg>
    </div>
  );
}
