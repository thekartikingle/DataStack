export function DataStackLogoMark({ className = "h-7 w-7" }: { className?: string }) {
  return (
    <svg
      viewBox="0 0 32 32"
      fill="none"
      aria-hidden="true"
      className={className}
    >
      <rect x="2" y="2" width="28" height="28" rx="6" stroke="#111827" strokeWidth="1.25" />
      <polygon points="16,7 25,12 16,17 7,12" stroke="#111827" strokeWidth="1.1" fill="#F3F4F6" />
      <polyline points="7,16.5 16,21.5 25,16.5" stroke="#111827" strokeWidth="1.1" />
      <polyline points="7,21 16,26 25,21" stroke="#6B7280" strokeWidth="0.9" />
      <circle cx="16" cy="12" r="1.4" fill="#111827" />
    </svg>
  );
}

export function HeroBlueprintSvg() {
  const rings = [28, 52, 76, 100, 124];
  const spokes = Array.from({ length: 12 }, (_, idx) => {
    const angle = (idx * Math.PI) / 6;
    return {
      x2: 220 + Math.cos(angle) * 136,
      y2: 120 + Math.sin(angle) * 136,
    };
  });
  return (
    <svg
      viewBox="0 0 440 240"
      fill="none"
      aria-hidden="true"
      className="h-full w-full select-none"
    >
      <defs>
        <pattern id="bp-hero-grid" width="20" height="20" patternUnits="userSpaceOnUse">
          <path d="M 20 0 L 0 0 0 20" stroke="#111827" strokeWidth="0.35" strokeOpacity="0.14" />
        </pattern>
      </defs>
      <rect width="440" height="240" fill="#FAFAFA" />
      <rect width="440" height="240" fill="url(#bp-hero-grid)" />

      {/* Outer calibration crosshairs */}
      <line x1="220" y1="0" x2="220" y2="240" stroke="#111827" strokeWidth="0.4" strokeOpacity="0.22" strokeDasharray="3 4" />
      <line x1="0" y1="120" x2="440" y2="120" stroke="#111827" strokeWidth="0.4" strokeOpacity="0.22" strokeDasharray="3 4" />

      {/* Concentric analysis rings */}
      {rings.map((r, i) => (
        <circle
          key={r}
          cx="220"
          cy="120"
          r={r}
          stroke="#111827"
          strokeWidth={i % 2 === 0 ? "0.45" : "0.3"}
          strokeOpacity={0.28 - i * 0.035}
          strokeDasharray={i === 3 ? "4 3" : undefined}
        />
      ))}

      {/* Radial mesh spokes */}
      {spokes.map((s, i) => (
        <line
          key={i}
          x1="220"
          y1="120"
          x2={s.x2}
          y2={s.y2}
          stroke="#111827"
          strokeWidth="0.3"
          strokeOpacity="0.16"
        />
      ))}

      {/* Isometric diamond layer */}
      <polygon points="220,46 314,120 220,194 126,120" stroke="#111827" strokeWidth="0.7" strokeOpacity="0.4" />
      <polygon points="220,70 282,120 220,170 158,120" stroke="#111827" strokeWidth="0.45" strokeOpacity="0.28" strokeDasharray="2 2" />

      {/* Signal trace geometry */}
      <polyline
        points="40,168 92,168 126,120 176,142 220,78 264,132 314,96 364,96 400,66"
        stroke="#111827"
        strokeWidth="1.1"
        strokeOpacity="0.78"
      />
      {[
        [126, 120],
        [176, 142],
        [220, 78],
        [264, 132],
        [314, 96],
      ].map(([cx, cy], idx) => (
        <g key={idx}>
          <circle cx={cx} cy={cy} r="5.5" stroke="#111827" strokeWidth="0.5" strokeOpacity="0.45" fill="#FFFFFF" />
          <circle cx={cx} cy={cy} r="2" fill="#111827" fillOpacity={idx === 2 ? "1" : "0.65"} />
        </g>
      ))}

      {/* Corner tick marks & technical markers */}
      <path d="M16 28 V16 H28" stroke="#111827" strokeWidth="0.75" strokeOpacity="0.4" />
      <path d="M412 16 H424 V28" stroke="#111827" strokeWidth="0.75" strokeOpacity="0.4" />
      <path d="M16 212 V224 H28" stroke="#111827" strokeWidth="0.75" strokeOpacity="0.4" />
      <path d="M412 224 H424 V212" stroke="#111827" strokeWidth="0.75" strokeOpacity="0.4" />

      <text x="26" y="34" fill="#6B7280" fontSize="8" letterSpacing="1.4" fontWeight="700">
        DS // 30-FEATURE VECTOR SPACE
      </text>
      <text x="26" y="218" fill="#6B7280" fontSize="8" letterSpacing="1.2">
        CHRONOLOGICAL SPLIT 70 / 15 / 15
      </text>
      <text x="318" y="218" fill="#6B7280" fontSize="8" letterSpacing="1.2">
        ADVISORY ONLY
      </text>
    </svg>
  );
}

export function ModuleBlueprintSvg({ variant }: { variant: "transactions" | "explainability" | "monitoring" }) {
  if (variant === "transactions") {
    return (
      <svg viewBox="0 0 280 96" fill="none" aria-hidden="true" className="h-full w-full">
        <defs>
          <pattern id="bp-mod-tx" width="16" height="16" patternUnits="userSpaceOnUse">
            <path d="M 16 0 L 0 0 0 16" stroke="#111827" strokeWidth="0.3" strokeOpacity="0.16" />
          </pattern>
        </defs>
        <rect width="280" height="96" fill="#FAFAFA" />
        <rect width="280" height="96" fill="url(#bp-mod-tx)" />
        {[24, 42, 60, 78].map((y, i) => (
          <g key={y}>
            <line x1="20" y1={y} x2="260" y2={y} stroke="#111827" strokeWidth="0.45" strokeOpacity={0.22 + i * 0.08} />
            <rect x="24" y={y - 6} width={44 + (i % 3) * 28} height="4" fill="#111827" fillOpacity={0.14 + i * 0.07} />
            <circle cx={190 + (i % 2) * 32} cy={y - 4} r="2.2" fill="#111827" fillOpacity="0.55" />
          </g>
        ))}
        <line x1="168" y1="10" x2="168" y2="86" stroke="#111827" strokeWidth="0.4" strokeDasharray="3 3" strokeOpacity="0.3" />
      </svg>
    );
  }

  if (variant === "explainability") {
    return (
      <svg viewBox="0 0 280 96" fill="none" aria-hidden="true" className="h-full w-full">
        <rect width="280" height="96" fill="#FAFAFA" />
        {[24, 48, 72].map((y) => (
          <line key={y} x1="18" y1={y} x2="262" y2={y} stroke="#111827" strokeWidth="0.25" strokeOpacity="0.16" />
        ))}
        <line x1="140" y1="10" x2="140" y2="86" stroke="#111827" strokeWidth="0.7" strokeOpacity="0.45" />
        <rect x="140" y="18" width="76" height="8" fill="#111827" fillOpacity="0.72" />
        <rect x="86" y="32" width="54" height="8" stroke="#111827" strokeWidth="0.7" fill="#FFFFFF" />
        <rect x="140" y="46" width="44" height="8" fill="#111827" fillOpacity="0.45" />
        <rect x="108" y="60" width="32" height="8" stroke="#111827" strokeWidth="0.7" fill="#F3F4F6" />
        <rect x="140" y="74" width="22" height="8" fill="#111827" fillOpacity="0.28" />
        <circle cx="140" cy="48" r="28" stroke="#111827" strokeWidth="0.3" strokeOpacity="0.2" strokeDasharray="2 3" />
      </svg>
    );
  }

  return (
    <svg viewBox="0 0 280 96" fill="none" aria-hidden="true" className="h-full w-full">
      <rect width="280" height="96" fill="#FAFAFA" />
      <polygon points="140,8 232,48 140,88 48,48" stroke="#111827" strokeWidth="0.35" strokeOpacity="0.24" />
      <polygon points="140,22 200,48 140,74 80,48" stroke="#111827" strokeWidth="0.35" strokeOpacity="0.24" />
      {[16, 36, 56, 76].map((y) => (
        <line key={y} x1="16" y1={y} x2="264" y2={y} stroke="#111827" strokeWidth="0.25" strokeOpacity="0.14" />
      ))}
      <polyline
        points="20,70 64,62 104,66 140,42 178,48 218,30 260,34"
        stroke="#111827"
        strokeWidth="1.05"
        strokeOpacity="0.78"
      />
      <polyline
        points="20,58 64,54 104,56 140,54 178,52 218,54 260,52"
        stroke="#6B7280"
        strokeWidth="0.65"
        strokeDasharray="3 3"
        strokeOpacity="0.7"
      />
      <circle cx="140" cy="42" r="3" fill="#111827" />
      <circle cx="218" cy="30" r="3" fill="#FFFFFF" stroke="#111827" strokeWidth="1" />
    </svg>
  );
}
