/** Theme-aware TechAtlas brand mark and dual-tone wordmark. */
export function BrandLogo({ compact = false }: { compact?: boolean }) {
  return (
    <div
      className={`flex items-center select-none ${compact ? "justify-center" : "gap-2.5"}`}
    >
      <svg
        className="h-[44px] w-[44px] shrink-0"
        viewBox="0 0 32 32"
        fill="none"
        xmlns="http://www.w3.org/2000/svg"
        aria-hidden="true"
      >
        <path
          d="M16 2.5L3.5 29H9.2L18.6 8.2L16 2.5Z"
          fill="var(--brand-mark-ink)"
        />
        <path
          d="M18.6 8.2L28.5 29H22.8L16 13.8L18.6 8.2Z"
          fill="var(--brand-mark-primary)"
        />
        <path
          d="M9.2 29L26.2 17.5L25.2 15.2L12.3 22.4L9.2 29Z"
          fill="var(--brand-mark-accent)"
        />
      </svg>
      {compact ? null : (
        <span className="text-wordmark tracking-tight">
          <span className="font-semibold text-[var(--sidebar-text)]">Tech</span>
          <span className="font-medium text-brand">Atlas</span>
        </span>
      )}
    </div>
  );
}
