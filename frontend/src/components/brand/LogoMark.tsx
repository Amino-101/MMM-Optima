interface LogoMarkProps {
  size?: number
  className?: string
}

/**
 * MMM Optima's mark: three concentric arcs shrinking in radius and rising
 * in opacity as they close in on a single point — a search space narrowing
 * to the optimum, rather than a literal chart/bar icon. No container badge;
 * it sits directly on the app's own dark surfaces.
 */
export function LogoMark({ size = 28, className }: LogoMarkProps) {
  return (
    <svg
      width={size}
      height={size}
      viewBox="0 0 32 32"
      fill="none"
      xmlns="http://www.w3.org/2000/svg"
      className={className}
      role="img"
      aria-label="MMM Optima"
    >
      <circle cx="24" cy="8" r="19" fill="none" stroke="var(--accent)" strokeWidth="1.6" opacity="0.25" />
      <circle cx="24" cy="8" r="12" fill="none" stroke="var(--accent)" strokeWidth="1.8" opacity="0.55" />
      <circle cx="24" cy="8" r="5.5" fill="none" stroke="var(--accent)" strokeWidth="2.1" opacity="0.9" />
      <circle cx="24" cy="8" r="2" fill="var(--signal)" />
    </svg>
  )
}
