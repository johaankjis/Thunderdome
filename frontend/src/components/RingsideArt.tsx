/** A brass sleigh bell. */
export function RingsideBellIcon({ className = '' }: { className?: string }) {
  return (
    <svg
      className={className}
      viewBox="0 0 16 16"
      width="32"
      height="32"
      shapeRendering="crispEdges"
      aria-hidden="true"
    >
      <path d="M6 1h4v2h2v2h1v6h-1v1H4v-1H3V5h1V3h2z" fill="#1d0d14" />
      <path d="M7 2h2v2h2v1h1v6H4V5h1V4h2z" fill="#dca634" />
      <path d="M5 5h2v1H6v3H5z" fill="#ffe17a" />
      <path d="M4 9h8v1H4z" fill="#a87420" />
      <path d="M6 12h4v2H6z" fill="#1d0d14" />
      <path d="M7 12h2v1H7z" fill="#a87420" />
    </svg>
  );
}

/** Candy cane ring ropes between two brass posts. */
export function RingRopes({ className = '' }: { className?: string }) {
  return <div className={`ring-ropes ${className}`} aria-hidden="true" />;
}

/** Kept for the header: a string of lights instead of spotlights. */
export function SpotlightBackdrop() {
  return <span className="spotlight-backdrop" aria-hidden="true" />;
}

export function CornerStarIcon({ corner }: { corner: 'a' | 'b' }) {
  const fill = corner === 'a' ? '#b91f35' : '#174e85';
  return (
    <svg viewBox="0 0 24 24" width="18" height="18" aria-hidden="true">
      <polygon
        points="12,2 15,9 22,9.5 16.5,14.2 18.2,21.5 12,17.6 5.8,21.5 7.5,14.2 2,9.5 9,9"
        fill={fill}
        stroke="#1d0d14"
        strokeWidth="1.5"
      />
    </svg>
  );
}
