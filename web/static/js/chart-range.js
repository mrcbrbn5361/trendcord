/* Trendcord - fiyat grafigi aralik secici (mevcut renk degiskenleriyle) */
(function () {
    'use strict';

    function cssVar(name, fallback) {
        var v = getComputedStyle(document.documentElement).getPropertyValue(name);
        return (v && v.trim()) || fallback;
    }

    function render(range) {
        var holder = document.getElementById('chartDataAll');
        var wrap = document.getElementById('chart-range-wrap');
        if (!holder || !wrap) return;
        var all;
        try { all = JSON.parse(holder.textContent); } catch (e) { return; }
        if (!all || !all.length) return;

        var days = { '1w': 7, '1m': 30, '6m': 180, '1y': 365 }[range] || 30;
        var cutoff = Date.now() - days * 86400000;
        var data = all.filter(function (d) {
            var ts = Date.parse(d.t);
            return isNaN(ts) || ts >= cutoff;
        });
        if (data.length < 2) data = all.slice(-30);
        if (data.length < 2) return;

        var primary = cssVar('--color-primary', '#F27A1A');
        var muted = cssVar('--color-on-surface-variant', '#6A625E');
        var W = 640, H = 220, PL = 14, PR = 14, PT = 24, PB = 28;
        var prices = data.map(function (d) { return d.p; });
        var min = Math.min.apply(null, prices), max = Math.max.apply(null, prices);
        if (min === max) { min -= 1; max += 1; }
        var pad = (max - min) * 0.08; min -= pad; max += pad;
        var x = function (i) { return PL + i * (W - PL - PR) / (data.length - 1); };
        var y = function (p) { return PT + (1 - (p - min) / (max - min)) * (H - PT - PB); };
        var points = data.map(function (d, i) { return x(i).toFixed(1) + ',' + y(d.p).toFixed(1); }).join(' ');
        var area = 'M' + PL + ',' + (H - PB) + ' L' + points.replace(/ /g, ' L') + ' L' + (W - PR) + ',' + (H - PB) + ' Z';
        var fmt = function (n) { return '₺' + Math.round(n).toLocaleString('tr-TR'); };
        var minIdx = prices.indexOf(Math.min.apply(null, prices));
        var maxIdx = prices.indexOf(Math.max.apply(null, prices));

        wrap.innerHTML = '<svg viewBox="0 0 ' + W + ' ' + H + '" class="w-full h-auto" role="img" aria-label="Fiyat grafiği">' +
            '<path d="' + area + '" fill="' + primary + '" opacity="0.10"></path>' +
            '<polyline points="' + points + '" fill="none" stroke="' + primary + '" stroke-width="2.5" stroke-linejoin="round"></polyline>' +
            '<circle cx="' + x(minIdx) + '" cy="' + y(prices[minIdx]) + '" r="4" fill="#10B981"></circle>' +
            '<circle cx="' + x(maxIdx) + '" cy="' + y(prices[maxIdx]) + '" r="4" fill="#EF4444"></circle>' +
            '<text x="' + PL + '" y="' + (H - 6) + '" font-size="11" fill="' + muted + '">' + (data[0].t || '').slice(0, 10) + '</text>' +
            '<text x="' + (W - PR) + '" y="' + (H - 6) + '" font-size="11" fill="' + muted + '" text-anchor="end">' + (data[data.length - 1].t || '').slice(0, 10) + '</text>' +
            '<text x="' + PL + '" y="14" font-size="11" fill="' + muted + '">' + fmt(max) + '</text>' +
            '</svg>';
    }

    document.addEventListener('DOMContentLoaded', function () {
        var buttons = document.querySelectorAll('[data-range]');
        if (!buttons.length) return;
        buttons.forEach(function (b) {
            b.addEventListener('click', function () {
                buttons.forEach(function (x) { x.classList.remove('bg-primary', 'text-on-primary'); });
                b.classList.add('bg-primary', 'text-on-primary');
                render(b.getAttribute('data-range'));
            });
        });
        render('1m');
    });
})();
