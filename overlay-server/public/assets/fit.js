/* Fit an overlay designed for 1080x1920 into whatever viewport it gets.
 *
 * WHY THIS EXISTS: TikTok LIVE Studio clamps a Link/browser source's viewport to
 * ~1080x1032 and then scales that viewport to the source rect on the canvas. For
 * a full-frame portrait overlay that is a 1920/1032 = 1.86x VERTICAL upscale -
 * which made the overlays look grainy and washy on TikTok.
 *
 * WHAT IT DID WRONG: it applied whenever the viewport aspect was not 9:16, so it
 * ALSO transformed ordinary OBS browser sources. The key/input overlay is a
 * 560x320 source, which got scale(0.52, 0.17) - a 3.1x vertical squash inside
 * OBS (regression seen 2026-12-03: "the key input overlay is squished
 * vertically"). OBS browser sources have a real viewport and must never be
 * touched.
 *
 * RULES NOW:
 *   1. never transform inside an OBS browser source (window.obsstudio is the
 *      OBS browser API) and never inside a normal browser;
 *   2. only transform when the viewport shows TikTok's clamp signature: the
 *      height is clamped to ~1032 for a 1080-wide viewport (ratio ~0.9556).
 *      Any other viewport is left alone.
 */
(function () {
  const DESIGN_W = 1080;
  const DESIGN_H = 1920;
  const CLAMP_RATIO = 1032 / 1080; // TikTok's clamped viewport height / width

  function reset() {
    if (!document.body) return;
    document.body.style.transform = '';
    document.body.style.transformOrigin = '';
    document.body.style.width = '';
    document.body.style.height = '';
    document.body.style.overflow = '';
  }

  function fit() {
    // 1. OBS browser source: real viewport, no clamp - never distort.
    if (window.obsstudio) {
      reset();
      return;
    }
    const vw = window.innerWidth || DESIGN_W;
    const vh = window.innerHeight || DESIGN_H;
    if (!vw || !vh) return;
    // 2. only the TikTok-clamped viewport gets the pre-squash.
    if (Math.abs(vh / vw - CLAMP_RATIO) > 0.02) {
      reset();
      return;
    }
    const sx = vw / DESIGN_W;
    const sy = vh / DESIGN_H;
    if (!document.body) return;
    document.body.style.transformOrigin = 'top left';
    document.body.style.width = DESIGN_W + 'px';
    document.body.style.height = DESIGN_H + 'px';
    document.body.style.transform = 'scale(' + sx + ', ' + sy + ')';
    document.body.style.overflow = 'hidden';
  }

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', fit);
  } else {
    fit();
  }
  window.addEventListener('resize', fit);
})();
