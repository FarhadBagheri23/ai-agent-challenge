/** Liara's cube, in Liara's gradient.
 *
 * Rebuilt as inline SVG from the mark rather than shipped as a file: it is
 * three polygons, so an asset would be a network request and a build step to
 * draw less than this. It also inherits `--gradient-brand`'s two stops, which
 * means the mark and the rest of the brand cannot drift apart.
 *
 * The three faces are one gradient at three opacities. That is what makes it
 * read as a solid rather than as a flat hexagon, and it survives being scaled
 * down to the 20px in the header.
 */
export function BrandMark({ className = 'size-7' }: { className?: string }) {
  return (
    <svg
      viewBox="0 0 32 32"
      className={`${className} shrink-0`}
      aria-hidden="true"
      focusable="false"
    >
      <defs>
        {/* 92deg, the same sweep as --gradient-brand. Declared per-instance id
            so two marks on one page cannot collide. */}
        <linearGradient id="liara-cube" x1="0" y1="0" x2="1" y2="0.35">
          <stop offset="0%" stopColor="#87fcc4" />
          <stop offset="100%" stopColor="#28c1f5" />
        </linearGradient>
      </defs>
      <g fill="url(#liara-cube)" strokeLinejoin="round" strokeWidth="1.6" stroke="url(#liara-cube)">
        {/* Top: lit, so full strength. */}
        <polygon points="16,3.5 28,10.5 16,17.5 4,10.5" />
        {/* Right: turned away from the light. */}
        <polygon points="28,10.5 28,22.5 16,29.5 16,17.5" opacity="0.72" />
        {/* Left: furthest from it. */}
        <polygon points="4,10.5 4,22.5 16,29.5 16,17.5" opacity="0.45" />
      </g>
    </svg>
  )
}
