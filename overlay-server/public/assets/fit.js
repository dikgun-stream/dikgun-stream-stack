/* Fit an overlay designed for 1080x1920 into whatever viewport it gets.
 *
 * TikTok LIVE Studio clamps a Link/browser source's viewport to ~1080x1032 and
 * then scales that viewport to the source rect on the canvas. For a full-frame
 * portrait overlay that is a 1920/1032 = 1.86x VERTICAL upscale - which is what
 * made the overlays look grainy and washy on TikTok while OBS (a real
 * 1080x1920 browser) looked fine.
 *
 * This pre-squashes the page by exactly the factor TL will stretch it, so the
 * final pixels land 1:1 with the design. When the viewport is already 9:16
 * (OBS, or a normal browser) the scales match and nothing is transformed.
 */
(function () {
  const DESIGN_W = 1080;
  const DESIGN_H = 1920;

  function fit() {
    const vw = window.innerWidth || DESIGN_W;
    const vh = window.innerHeight || DESIGN_H;
    if (!vw || !vh) return;
    const sx = vw / DESIGN_W;
    const sy = vh / DESIGN_H;
    // only intervene when the viewport aspect is materially off the 9:16 design
    if (Math.abs(sx - sy) < 0.02) {
      document.documentElement.style.removeProperty('--fit-transform');
      if (document.body) {
        document.body.style.transform = '';
        document.body.style.transformOrigin = '';
        document.body.style.width = '';
        document.body.style.height = '';
        document.body.style.overflow = '';
      }
      return;
    }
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
