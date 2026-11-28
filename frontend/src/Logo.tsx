export function Logo({ size = 40 }: { size?: number }) {
  return (
    <svg width={size} height={size} viewBox="0 0 48 48" aria-hidden="true">
      <defs>
        <linearGradient id="mb-grad" x1="0" y1="0" x2="1" y2="1">
          <stop offset="0%" stopColor="#6366F1" />
          <stop offset="55%" stopColor="#8B5CF6" />
          <stop offset="100%" stopColor="#EC4899" />
        </linearGradient>
      </defs>
      <rect x="2" y="2" width="44" height="44" rx="14" fill="url(#mb-grad)" />
      <path
        d="M14 22c0-5.5 4.5-10 10-10s10 4.5 10 10-4.5 10-10 10h-6l-4 4v-6.2A9.9 9.9 0 0 1 14 22Z"
        fill="#fff"
        opacity="0.95"
      />
      <path d="M19.5 23.5c1.3 1.6 2.8 2.4 4.5 2.4s3.2-.8 4.5-2.4" stroke="#8B5CF6" strokeWidth="2.2" fill="none" strokeLinecap="round" />
      <circle cx="20" cy="19.5" r="1.6" fill="#6366F1" />
      <circle cx="28" cy="19.5" r="1.6" fill="#6366F1" />
    </svg>
  );
}

export function Brand() {
  return (
    <div className="brand">
      <Logo />
      <div>
        <div className="brand-name">myBuddy</div>
        <div className="brand-tag">Talk it out. We're listening.</div>
      </div>
    </div>
  );
}
