// swissnational theme: drifting emoji particles (fall)
window.THEME = { confetti: ["#d52b1e", "#ffffff", "#ff6b5e", "#f1c40f"] };
(function () {
    var glyphs = ["🇨🇭", "🎆", "🧀", "🏔️", "🎇"], mode = 'fall', N = 38, SZ = [14, 26], SP = [25, 55];
    var cv = document.createElement('canvas'); cv.id = 'theme-fx'; document.body.prepend(cv);
    var ctx = cv.getContext('2d'), W, H, ps = [];
    function size() { W = cv.width = innerWidth; H = cv.height = innerHeight; }
    size(); addEventListener('resize', size);
    function rnd(a, b) { return a + Math.random() * (b - a); }
    function spawn(p, initial) {
        p.g = glyphs[Math.floor(Math.random() * glyphs.length)];
        p.s = rnd(SZ[0], SZ[1]); p.v = rnd(SP[0], SP[1]); p.ph = rnd(0, 6.28); p.rot = rnd(0, 6.28); p.vr = rnd(-1, 1);
        if (mode === 'fly') { p.x = initial ? rnd(0, 1) : -0.05; p.y = rnd(0.05, 0.85); }
        else { p.x = rnd(0, 1); p.y = initial ? rnd(0, 1) : (mode === 'rise' ? 1.05 : -0.05); }
        return p;
    }
    for (var i = 0; i < N; i++) ps.push(spawn({}, true));
    var reduce = matchMedia('(prefers-reduced-motion: reduce)').matches, last = performance.now();
    function draw(dt) {
        ctx.clearRect(0, 0, W, H);
        ctx.globalAlpha = 0.8; ctx.textAlign = 'center'; ctx.textBaseline = 'middle';
        ps.forEach(function (p) {
            if (dt) {
                p.ph += dt; p.rot += p.vr * dt;
                if (mode === 'fly') { p.x += p.v * dt / W; p.y += Math.sin(p.ph * 2) * 0.0006; if (p.x > 1.05) spawn(p, false); }
                else if (mode === 'rise') { p.y -= p.v * dt / H; if (p.y < -0.05) spawn(p, false); }
                else { p.y += p.v * dt / H; if (p.y > 1.05) spawn(p, false); }
            }
            ctx.save();
            ctx.translate(p.x * W + (mode === 'fly' ? 0 : Math.sin(p.ph) * 16), p.y * H);
            if (mode !== 'fly') ctx.rotate(Math.sin(p.rot) * 0.6);
            ctx.font = p.s + 'px serif';
            ctx.fillText(p.g, 0, 0);
            ctx.restore();
        });
    }
    if (reduce) { draw(0); return; }
    (function tick(t) {
        draw(Math.min(0.05, (t - last) / 1000)); last = t;
        requestAnimationFrame(tick);
    })(last);
})();
