import { aspectOf } from './postAspect'
// The shared measures every BetterPosts layout is drawn to. Change one here and
// every layout that uses it moves with it.
//
// EDGE: how far content sits in from the post's left and right edges (and the
// sponsor slots and past-results strips with it). The classic layouts used 56
// and the Design and Clean layouts 48; one margin now, the roomier-for-content
// of the two, so no layout loses width.
export const EDGE = 48

// CREDIT_H: the height of the platform credit mark on every layout. Layouts that
// grow at portrait and story (the Design and Clean `f` factor) use creditSize(f).
// The Design layouts drew it at 30 and the classic ones at 40 to 52; one size now.
export const CREDIT_H = 38
export const creditSize = (f = 1) => Math.round(CREDIT_H * f)

// KICKER: the small mono line under a heading ("// ROUND 5 · SAT 26 SEP") and
// the section label above a block ("// MATCH RESULT"). One size each, and one gap
// between a heading and its round line.
export const KICKER = { size: 14, label: 12, gap: 12 }

// The club crest in a layout's header corner. The classic round layouts use
// headCrest(width, height) (it grows a little at portrait and story); the Design
// and Clean layouts, which scale by their `f` factor, use designCrest(f).
export const HEAD_CREST = { square: 100, portrait: 108, story: 120 }
export const headCrest = (width = 1080, height = 1080) => HEAD_CREST[aspectOf(width, height)] || HEAD_CREST.square
export const DESIGN_CREST = 80
export const designCrest = (f = 1) => Math.round(DESIGN_CREST * f)
