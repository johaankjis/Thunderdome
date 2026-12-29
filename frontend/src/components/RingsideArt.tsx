export function RingsideBellIcon({ className = '' }: { className?: string }) {
  return (
    <svg
      className={className}
      viewBox="0 0 48 48"
      width="32"
      height="32"
      fill="none"
      aria-hidden="true"
    >
      <circle cx="24" cy="24" r="19" fill="#F2B705" stroke="#14120F" strokeWidth="3" />
      <circle cx="24" cy="24" r="13" fill="none" stroke="#14120F" strokeWidth="2" strokeDasharray="3 3" />
      <circle cx="24" cy="24" r="4" fill="#14120F" />
      <path d="M36 9L43 4" stroke="#F2B705" strokeWidth="3" strokeLinecap="square" />
      <path d="M40 16L46 14" stroke="#F2B705" strokeWidth="3" strokeLinecap="square" />
      <path d="M12 9L5 4" stroke="#F2B705" strokeWidth="3" strokeLinecap="square" />
    </svg>
  );
}

export function RingRopes({ className = '' }: { className?: string }) {
  return (
    <div className={`ring-ropes ${className}`} aria-hidden="true">
      <svg viewBox="0 0 960 36" preserveAspectRatio="none" width="100%" height="28">
        <rect x="0" y="2" width="18" height="32" fill="#B51A2B" stroke="#14120F" strokeWidth="2" />
        <rect x="942" y="2" width="18" height="32" fill="#124899" stroke="#14120F" strokeWidth="2" />
        <line x1="18" y1="8" x2="942" y2="8" stroke="#B51A2B" strokeWidth="3" />
        <line x1="18" y1="18" x2="942" y2="18" stroke="#14120F" strokeWidth="3" />
        <line x1="18" y1="28" x2="942" y2="28" stroke="#124899" strokeWidth="3" />
      </svg>
    </div>
  );
}

export function SpotlightBackdrop() {
  return (
    <svg
      className="spotlight-backdrop"
      viewBox="0 0 1200 180"
      preserveAspectRatio="none"
      aria-hidden="true"
    >
      <polygon points="180,0 40,180 340,180" fill="rgba(242, 183, 5, 0.10)" />
      <polygon points="600,0 430,180 770,180" fill="rgba(247, 243, 232, 0.08)" />
      <polygon points="1020,0 860,180 1160,180" fill="rgba(242, 183, 5, 0.10)" />
    </svg>
  );
}

export function CornerStarIcon({ corner }: { corner: 'a' | 'b' }) {
  const fill = corner === 'a' ? '#B51A2B' : '#124899';
  return (
    <svg viewBox="0 0 24 24" width="18" height="18" aria-hidden="true">
      <polygon
        points="12,2 15,9 22,9.5 16.5,14.2 18.2,21.5 12,17.6 5.8,21.5 7.5,14.2 2,9.5 9,9"
        fill={fill}
        stroke="#14120F"
        strokeWidth="1.5"
      />
    </svg>
  );
}
