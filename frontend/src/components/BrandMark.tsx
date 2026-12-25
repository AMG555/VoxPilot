export function BrandMark({ className = 'h-8 w-8' }: { className?: string }) {
  return (
    <svg viewBox="0 0 32 32" fill="none" className={className} aria-hidden="true">
      <defs>
        <linearGradient
          id="vp-brand-wave"
          x1="5"
          y1="5"
          x2="27"
          y2="26"
          gradientUnits="userSpaceOnUse"
        >
          <stop stopColor="#BAE6FD" />
          <stop offset="0.5" stopColor="#38BDF8" />
          <stop offset="1" stopColor="#0284C7" />
        </linearGradient>
      </defs>
      <rect x="4.5" y="5" width="3.2" height="20" rx="1.6" fill="url(#vp-brand-wave)" />
      <rect
        x="9.7"
        y="11"
        width="3.2"
        height="14"
        rx="1.6"
        fill="url(#vp-brand-wave)"
        fillOpacity="0.92"
      />
      <rect
        x="14.4"
        y="17"
        width="3.2"
        height="8"
        rx="1.6"
        fill="url(#vp-brand-wave)"
        fillOpacity="0.82"
      />
      <rect
        x="19.1"
        y="11"
        width="3.2"
        height="14"
        rx="1.6"
        fill="url(#vp-brand-wave)"
        fillOpacity="0.92"
      />
      <rect x="24.3" y="5" width="3.2" height="20" rx="1.6" fill="url(#vp-brand-wave)" />
    </svg>
  );
}
