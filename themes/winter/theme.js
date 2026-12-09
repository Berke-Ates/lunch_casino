// Winter theme: falling snow + christmas lights
window.THEME = { confetti: ['#ffffff', '#9fd3ff', '#ff3b3b', '#3bd16f'] };
(function () {
    var colors = ['#ff3b3b', '#ffd23f', '#3bd16f', '#3b9cff', '#ff7bd5'];
    document.querySelectorAll('.card').forEach(function (card) {
        var n = Math.max(6, Math.floor(card.offsetWidth / 34));
        var box = document.createElement('div');
        box.className = 'lights';
        for (var k = 0; k < n; k++) {
            var b = document.createElement('i');
            b.style.setProperty('--c', colors[k % colors.length]);
            box.appendChild(b);
        }
        card.appendChild(box);
    });
    var cv = document.createElement('canvas'); cv.id = 'theme-snow'; document.body.prepend(cv);
    var ctx = cv.getContext('2d'), flakes = [], W, H;
    function size() { W = cv.width = innerWidth; H = cv.height = innerHeight; }
    size(); addEventListener('resize', size);
    for (var i = 0; i < 110; i++) flakes.push({ x: Math.random(), y: Math.random(), r: 1 + Math.random() * 2.6, v: 18 + Math.random() * 30, p: Math.random() * 6.28 });
    if (matchMedia('(prefers-reduced-motion: reduce)').matches) return;
    var last = performance.now();
    (function tick(t) {
        var dt = Math.min(0.05, (t - last) / 1000); last = t;
        ctx.clearRect(0, 0, W, H);
        ctx.fillStyle = 'rgba(255,255,255,0.7)';
        flakes.forEach(function (f) {
            f.y += f.v * dt / H; f.p += dt;
            if (f.y > 1.02) { f.y = -0.02; f.x = Math.random(); }
            ctx.beginPath();
            ctx.arc(f.x * W + Math.sin(f.p) * 14, f.y * H, f.r, 0, 6.283);
            ctx.fill();
        });
        requestAnimationFrame(tick);
    })(last);
})();
