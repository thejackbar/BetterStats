// Outline-only ("hollow") type for every BetterPosts layout.
//
// `-webkit-text-stroke` strokes every contour in the font file. Most club display
// fonts are variable fonts whose letters are built from overlapping pieces, so the
// stroke draws those joins too: lines through the middle of an R, triangles inside
// a V or W. That is not fixable in CSS, so hollow type is drawn another way: the
// text is painted solid, then an SVG filter keeps only a band `width` pixels wide
// inside the edge of the painted shape (the shape eroded, cut out of itself). The
// painted shape is the union of the pieces, so there are no joins to draw, with
// any font.
//
// The filter is defined inside the element itself, so a PNG export (which clones
// the post into its own SVG image) carries it along.
import { useId } from 'react'

export function Hollow({ color, width = 3, as: Tag = 'div', style, children, ...rest }) {
  const id = `hollow${useId().replace(/[^a-zA-Z0-9]/g, '')}`
  const r = Math.max(0.6, Number(width) || 0)
  return (
    <Tag data-hollow="" {...rest}
      style={{ position: 'relative', ...style, color, WebkitTextStroke: undefined, filter: `url(#${id})` }}>
      <svg aria-hidden="true" width="0" height="0" focusable="false"
        style={{ position: 'absolute', width: 0, height: 0, overflow: 'hidden', pointerEvents: 'none' }}>
        <filter id={id} x="-2%" y="-2%" width="104%" height="104%" colorInterpolationFilters="sRGB">
          <feMorphology in="SourceAlpha" operator="erode" radius={r} result="inner" />
          <feComposite in="SourceGraphic" in2="inner" operator="out" />
        </filter>
      </svg>
      {children}
    </Tag>
  )
}
Hollow.displayName = 'Hollow'
