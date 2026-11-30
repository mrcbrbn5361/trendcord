/* Trendcord - ortak istemci davranislari
   Tum sayfalar bu dosyayi yukler; sayfaya ozel inline <script> ve onclick
   yoktur (CSP uyumlu, tek indirilebilir ve onbelleklenebilir). */
(function () {
    'use strict';

    var FOCUSABLE = 'a[href],button:not([disabled]),input:not([disabled]):not([type=hidden]),select:not([disabled]),textarea:not([disabled]),[tabindex]:not([tabindex="-1"])';

    /* ---------------- Tema ---------------- */
    function applyThemeIcon() {
        var isDark = document.documentElement.classList.contains('dark');
        document.querySelectorAll('.theme-toggle-icon').forEach(function (icon) {
            var use = icon.tagName === 'svg' ? icon.querySelector('use') : null;
            if (use) {
                use.setAttribute('href', isDark ? '#i-light_mode' : '#i-dark_mode');
            }
            icon.classList.add('rotate');
            setTimeout(function () { icon.classList.remove('rotate'); }, 400);
        });
        var label = document.getElementById('themeLabel');
        if (label) label.textContent = isDark ? 'Açık Tema' : 'Koyu Tema';
    }

    function toggleTheme() {
        var html = document.documentElement;
        if (html.classList.contains('dark')) {
            html.classList.remove('dark');
            localStorage.setItem('trendcord-theme', 'light');
        } else {
            html.classList.add('dark');
            localStorage.setItem('trendcord-theme', 'dark');
        }
        applyThemeIcon();
        /* Tema bagimli gorseller (orn. fiyat grafigi) kendini yenilesin */
        document.dispatchEvent(new CustomEvent('themechange', { detail: { dark: html.classList.contains('dark') } }));
    }

    /* ---------------- Modal / Drawer ---------------- */
    var openModal = null;
    var lastFocused = null;

    function focusablesIn(el) {
        return Array.prototype.filter.call(
            el.querySelectorAll(FOCUSABLE),
            function (n) { return n.offsetParent !== null || n === document.activeElement; }
        );
    }

    function lockPage(on) {
        document.body.style.overflow = on ? 'hidden' : '';
    }

    /* Ekrani modal arkasinda erisilemaz yapar (klavye + ekran okuyucu)
       Modal her zaman <body> cocugu olmak zorunda degil (dashboard'da
       <main> icinde). Govde cocuklarini inert yapmak modalun kendisini de
       inert yapar; bu yuzden modalden <body>'ye kadar her seviyede yalnizca
       kardesleri inertliyoruz. */
    function setBackgroundInert(on, exceptEl) {
        if (!on) {
            document.querySelectorAll('[data-was-inert]').forEach(function (n) {
                n.removeAttribute('inert');
                n.removeAttribute('data-was-inert');
            });
            return;
        }
        var node = exceptEl;
        while (node && node !== document.body) {
            var parent = node.parentElement;
            if (!parent) break;
            Array.prototype.forEach.call(parent.children, function (sib) {
                if (sib === node) return;
                if (sib.classList.contains('icon-sprite')) return;
                if (sib.hasAttribute('inert')) return;
                sib.setAttribute('data-was-inert', '');
                sib.setAttribute('inert', '');
            });
            node = parent;
        }
    }

    function showModal(el) {
        if (!el || el === openModal) return;
        if (openModal) hideModal(openModal);
        lastFocused = document.activeElement;
        openModal = el;
        el.hidden = false;
        document.documentElement.classList.add('has-open-modal');
        lockPage(true);
        setBackgroundInert(true, el);
        requestAnimationFrame(function () {
            requestAnimationFrame(function () { el.dataset.modalOpen = 'true'; });
        });
        var f = focusablesIn(el);
        if (f.length) f[0].focus();
        document.querySelectorAll('[data-modal-open-btn="' + el.id + '"]').forEach(function (b) {
            b.setAttribute('aria-expanded', 'true');
        });
    }

    function hideModal(el) {
        if (!el) return;
        el.dataset.modalOpen = 'false';
        clearTimeout(el._closeTimer);
        el._closeTimer = setTimeout(function () {
            if (el.dataset.modalOpen !== 'true') el.hidden = true;
        }, 300);
        if (openModal === el) {
            openModal = null;
            document.documentElement.classList.remove('has-open-modal');
            lockPage(false);
            setBackgroundInert(false, el);
            if (lastFocused && document.contains(lastFocused)) lastFocused.focus();
            lastFocused = null;
        }
        document.querySelectorAll('[data-modal-open-btn="' + el.id + '"]').forEach(function (b) {
            b.setAttribute('aria-expanded', 'false');
        });
    }

    function toggleModal(id) {
        var el = document.getElementById(id);
        if (!el) return;
        if (el.dataset.modalOpen === 'true' || !el.hidden) hideModal(el);
        else showModal(el);
    }

    /* Klavye: Escape kapatir, Tab modal icinde hapsolur */
    document.addEventListener('keydown', function (e) {
        if (!openModal) return;
        if (e.key === 'Escape') {
            e.preventDefault();
            hideModal(openModal);
            return;
        }
        if (e.key !== 'Tab') return;
        var f = focusablesIn(openModal);
        if (!f.length) return;
        var first = f[0], last = f[f.length - 1];
        if (e.shiftKey && document.activeElement === first) { e.preventDefault(); last.focus(); }
        else if (!e.shiftKey && document.activeElement === last) { e.preventDefault(); first.focus(); }
    });

    /* ---------------- Form dogrulama (alert yerine erisilebilir mesaj) ---------------- */
    function fieldError(input, message) {
        var box = input.closest('form') && input.closest('form').querySelector('[data-form-error]');
        if (box) {
            box.textContent = message;
            box.hidden = false;
        }
        input.setAttribute('aria-invalid', 'true');
        input.focus();
    }
    function clearFieldError(input) {
        var box = input.closest('form') && input.closest('form').querySelector('[data-form-error]');
        if (box) { box.textContent = ''; box.hidden = true; }
        input.removeAttribute('aria-invalid');
    }

    /* ---------------- Olay delegasyonu ---------------- */
    document.addEventListener('click', function (e) {
        var t = e.target;
        if (!(t instanceof Element)) return;

        var themeBtn = t.closest('[data-theme-toggle]');
        if (themeBtn) { toggleTheme(); return; }

        var openBtn = t.closest('[data-modal-open-btn]');
        if (openBtn) {
            toggleModal(openBtn.dataset.modalOpenBtn);
            if (openBtn.hasAttribute('data-also-theme')) toggleTheme();
            return;
        }

        /* Arka plana tiklama: yalnizca kendi kendine tiklanan hedef kapatir */
        if (t.matches('[data-modal-backdrop]') && t === e.target) {
            var holder = t.closest('[id]');
            if (holder && holder.dataset.modalOpen === 'true') hideModal(holder);
            return;
        }

        var closeBtn = t.closest('[data-modal-close]');
        if (closeBtn) { hideModal(closeBtn.closest('[id]')); return; }

        var dismiss = t.closest('[data-dismiss]');
        if (dismiss) {
            var raw = parseInt(dismiss.dataset.dismiss, 10);
            var depth = isNaN(raw) ? 1 : raw;
            var node = dismiss;
            for (var i = 0; i < depth; i++) node = node.parentElement;
            if (node) node.remove();
            return;
        }

        var tab = t.closest('[data-tab]');
        if (tab) { showTab(tab.dataset.tab); return; }

        var prodFilter = t.closest('[data-filter-products]');
        if (prodFilter) { filterRows(prodFilter.dataset.filterProducts || ''); return; }

        var copy = t.closest('[data-copy]');
        if (copy) { copyToClipboard(copy); return; }
    });

    document.addEventListener('input', function (e) {
        var t = e.target;
        if (!(t instanceof Element)) return;
        if (t.matches('[data-filter-input]')) { filterRows(t.value); return; }
        if (t.matches('input,textarea')) clearFieldError(t);
    });

    document.addEventListener('submit', function (e) {
        var form = e.target;
        if (!(form instanceof Element)) return;

        if (form.hasAttribute('data-requires-guild')) {
            var g = form.querySelector('[name=guild_id]');
            if (!g || !g.value) {
                e.preventDefault();
                fieldError(g || form.querySelector('input,select'), 'Lütfen önce bir sunucu seçin.');
                return;
            }
        }
        var msg = form.getAttribute('data-confirm');
        if (msg && !window.confirm(msg)) e.preventDefault();
    });

    function copyToClipboard(btn) {
        var text = btn.dataset.copy;
        var done = function () {
            var old = btn.dataset.copyLabel || btn.getAttribute('aria-label');
            btn.dataset.copyLabel = old;
            btn.setAttribute('aria-label', 'Kopyalandı');
            btn.classList.add('copied');
            setTimeout(function () {
                btn.setAttribute('aria-label', old);
                btn.classList.remove('copied');
            }, 1600);
        };
        if (navigator.clipboard && navigator.clipboard.writeText) {
            navigator.clipboard.writeText(text).then(done, done);
        } else {
            var ta = document.createElement('textarea');
            ta.value = text; document.body.appendChild(ta); ta.select();
            try { document.execCommand('copy'); } catch (err) { /* yoksay */ }
            ta.remove(); done();
        }
    }

    /* ---------------- Sekmeler ---------------- */
    function showTab(name) {
        var panel = document.getElementById('panel-' + name);
        if (!panel) return;
        document.querySelectorAll('.tab-panel').forEach(function (p) {
            p.hidden = true;
            p.classList.add('hidden');
        });
        panel.hidden = false;
        panel.classList.remove('hidden');
        document.querySelectorAll('[data-tab]').forEach(function (t) {
            var on = t.dataset.tab === name;
            t.setAttribute('aria-selected', on ? 'true' : 'false');
            t.setAttribute('tabindex', on ? '0' : '-1');
            t.classList.toggle('bg-primary', on);
            t.classList.toggle('text-on-primary', on);
            t.classList.toggle('bg-surface-container-high', !on);
            t.classList.toggle('text-on-surface-variant', !on);
        });
    }

    /* ---------------- Arama / filtreleme ----------------
       Satirlar data-filter-row + data-name ile isaretlidir; boylece ic ice
       baglanti/bolum farklari filtreyi bozmaz. */
    function filterRows(query) {
        var q = (query || '').toLowerCase().trim();
        var rows = document.querySelectorAll('[data-filter-row]');
        var shown = 0;
        rows.forEach(function (r) {
            var hit = !q || (r.dataset.name || '').toLowerCase().includes(q);
            r.hidden = !hit;
            r.style.display = hit ? (r.dataset.filterShow || '') : 'none';
            if (hit) shown++;
        });
        document.querySelectorAll('[data-filter-empty]').forEach(function (box) {
            box.hidden = shown !== 0;
        });
        document.querySelectorAll('[data-filter-count]').forEach(function (el) {
            el.textContent = String(shown);
        });
        syncBulkBar();
    }


    /* ---------------- Scroll golgesi ---------------- */
    /* Kaydirma container'i govde (bkz. input.css): html sabit, body kayar.
       Bu yuzden window.scrollY degil, body's scrollTop okunur. */
    function scrollTop() {
        return document.body ? document.body.scrollTop : (window.scrollY || 0);
    }
    var scrollTicking = false;
    var scrollHost = document.body || window;
    scrollHost.addEventListener('scroll', function () {
        if (scrollTicking) return;
        scrollTicking = true;
        requestAnimationFrame(function () {
            document.querySelectorAll('[data-site-header]').forEach(function (h) {
                h.classList.toggle('is-scrolled', scrollTop() > 24);
            });
            scrollTicking = false;
        });
    }, { passive: true });

    /* ---------------- Scroll reveal ---------------- */
    function initReveal() {
        var cards = document.querySelectorAll('.glass-card');
        if (!cards.length) return;
        if (window.matchMedia('(prefers-reduced-motion: reduce)').matches) return;
        document.querySelectorAll('.grid').forEach(function (grid) {
            grid.querySelectorAll(':scope > .glass-card').forEach(function (card, i) {
                card.style.setProperty('--reveal-delay', Math.min(i * 80, 320) + 'ms');
            });
        });
        var observer = new IntersectionObserver(function (entries) {
            entries.forEach(function (entry) {
                if (!entry.isIntersecting) return;
                entry.target.classList.add('is-visible');
                observer.unobserve(entry.target);
            });
        }, { threshold: 0.08, rootMargin: '0px 0px -32px 0px' });
        cards.forEach(function (card) {
            card.classList.add('reveal');
            observer.observe(card);
        });
    }

    /* ---------------- Gorsel hata yonetimi ----------------
       Uzak gorsel yuklenemediginde yerel SVG'ye gecer. Boylece ucuncu
       taraf (placehold.co) HTML'de hic geçmez ve CSP skiple uyumludur. */
    var PLACEHOLDER = '/static/img/placeholder.svg';
    var AVATAR_FALLBACK = '/static/img/avatar-fallback.svg';
    window.addEventListener('error', function (e) {
        var el = e.target;
        if (!(el instanceof HTMLImageElement)) return;
        if (el.dataset.fallbackDone) return;
        el.dataset.fallbackDone = '1';
        if (el.hasAttribute('data-hide-on-error')) {
            el.style.display = 'none';
            var next = el.nextElementSibling;
            if (next && el.hasAttribute('data-show-next')) next.style.display = el.dataset.showNext;
            return;
        }
        var kind = el.dataset.fallback;
        if (!kind) kind = /\/avatars\/|\/icons\//.test(el.src) ? 'avatar' : 'product';
        el.src = kind === 'avatar' ? AVATAR_FALLBACK : PLACEHOLDER;
    }, true);

    /* ---------------- Baslat ---------------- */
    function adoptOpenModals() {
        /* Sunucu tarafi acilan dialog'lar (orn. ?added=1 basari modali):
           zaten acik gelirler; odak tuzagini ve arka plan inert'ini devral. */
        var open = document.querySelectorAll('[data-modal-open="true"]');
        if (!open.length) return;
        var el = open[open.length - 1];
        openModal = el;
        lockPage(true);
        setBackgroundInert(true, el);
        var f = focusablesIn(el);
        if (f.length) f[0].focus();
    }

    /* ---------- Toplu urun secimi / silme ---------- */
    function bulkBoxes() {
        return Array.prototype.slice.call(document.querySelectorAll('[data-bulk-check]'));
    }
    function syncBulkBar() {
        var bar = document.querySelector('[data-bulk-bar]');
        if (!bar) return;
        var boxes = bulkBoxes().filter(function (b) { return b.offsetParent !== null; });
        var checked = boxes.filter(function (b) { return b.checked; });
        var count = bar.querySelector('[data-bulk-count]');
        var ids = bar.querySelector('[data-bulk-ids]');
        var allBtn = document.querySelector('[data-bulk-select-all]');
        if (count) count.textContent = String(checked.length);
        if (ids) ids.value = checked.map(function (b) { return b.value; }).join(',');
        if (allBtn) {
            var allOn = boxes.length > 0 && checked.length === boxes.length;
            allBtn.setAttribute('aria-pressed', allOn ? 'true' : 'false');
            allBtn.textContent = allOn ? 'Seçimi Kaldır' : 'Tümünü Seç';
        }
        if (checked.length) bar.removeAttribute('hidden');
        else bar.setAttribute('hidden', '');
    }
    function initBulk() {
        var bar = document.querySelector('[data-bulk-bar]');
        if (!bar) return;
        document.addEventListener('change', function (e) {
            if (e.target instanceof Element && e.target.matches('[data-bulk-check]')) syncBulkBar();
        });
        var allBtn = document.querySelector('[data-bulk-select-all]');
        if (allBtn) {
            allBtn.addEventListener('click', function () {
                var boxes = bulkBoxes().filter(function (b) { return b.offsetParent !== null; });
                var turnOn = boxes.some(function (b) { return !b.checked; });
                boxes.forEach(function (b) { b.checked = turnOn; });
                syncBulkBar();
            });
        }
        var clear = bar.querySelector('[data-bulk-clear]');
        if (clear) {
            clear.addEventListener('click', function () {
                bulkBoxes().forEach(function (b) { b.checked = false; });
                syncBulkBar();
            });
        }
        syncBulkBar();
    }

    function init() {
        applyThemeIcon();
        initReveal();
        initBulk();
        document.querySelectorAll('[data-modal-open-btn]').forEach(function (b) {
            b.setAttribute('aria-expanded', 'false');
        });
        adoptOpenModals();
        /* Bakim sayfasi: data-auto-reload="30000" ile periyodik yenileme */
        var reload = document.querySelector('[data-auto-reload]');
        if (reload) setTimeout(function () { location.reload(); }, parseInt(reload.dataset.autoReload, 10) || 30000);
    }
    if (document.readyState === 'loading') {
        document.addEventListener('DOMContentLoaded', init);
    } else {
        init();
    }
})();

/* Komutlar sayfasi: komut detay paneli */
document.addEventListener('DOMContentLoaded', function () {
    var detail = document.getElementById('cmd-detail');
    var nameEl = document.getElementById('cmd-detail-name');
    var descEl = document.getElementById('cmd-detail-desc');
    var closeBtn = document.getElementById('cmd-detail-close');
    if (!detail || !nameEl || !descEl) return;

    document.querySelectorAll('.cmd-chip').forEach(function (chip) {
        chip.addEventListener('click', function () {
            var name = chip.getAttribute('data-name') || '';
            var desc = chip.getAttribute('data-desc') || 'Bu komut için açıklama mevcut değil.';
            nameEl.textContent = '/' + name;
            descEl.textContent = desc;
            detail.classList.remove('hidden');
            detail.scrollIntoView({ behavior: 'smooth', block: 'nearest' });
        });
    });

    if (closeBtn) closeBtn.addEventListener('click', function () {
        detail.classList.add('hidden');
    });
});

/* Navbar "Daha" menusu */
document.addEventListener('DOMContentLoaded', function () {
    var btn = document.querySelector('[data-nav-more]');
    var menu = document.getElementById('navMoreMenu');
    if (!btn || !menu) return;

    function close() {
        menu.hidden = true;
        btn.setAttribute('aria-expanded', 'false');
    }
    btn.addEventListener('click', function (e) {
        e.preventDefault();
        var open = menu.hidden;
        menu.hidden = !open;
        btn.setAttribute('aria-expanded', open ? 'true' : 'false');
    });
    document.addEventListener('click', function (e) {
        if (!menu.hidden && !btn.contains(e.target) && !menu.contains(e.target)) close();
    });
    document.addEventListener('keydown', function (e) {
        if (e.key === 'Escape') close();
    });
});

/* Kirik urun gorselleri icin temiz placeholder (dis CDN engellerine karsi) */
function tcFallbackImage(img) {
    if (!img || img.tagName !== 'IMG' || img.dataset.fallback !== 'product') return;
    var box = img.closest('.tc-product-img, .mp-product-img');
    if (!box || box.dataset.fallbackDone) return;
    box.dataset.fallbackDone = '1';
    var card = img.closest('.tc-product, .mp-product');
    var store = '';
    if (card) {
        var m = card.textContent.match(/([A-Za-zÇçİıÖöŞşÜüğĞ]+)\s+mağazasında/i);
        if (m) store = m[1];
    }
    box.innerHTML = '<div style="display:flex;flex-direction:column;align-items:center;justify-content:center;height:100%;gap:6px;color:var(--muted)">' +
        '<svg class="icon" style="font-size:34px;opacity:.5" aria-hidden="true"><use href="#i-inventory_2"/></svg>' +
        '<span style="font-size:11px">' + (store || 'Ürün görseli') + '</span></div>';
}
document.addEventListener('error', function (e) { tcFallbackImage(e.target); }, true);
document.addEventListener('DOMContentLoaded', function () {
    document.querySelectorAll('img[data-fallback="product"]').forEach(function (img) {
        if (img.complete && img.naturalWidth === 0) tcFallbackImage(img);
    });
});

/* Navbar kategori panelleri: sadece biri acik kalsin, dis tiklayinca kapanirsin */
document.addEventListener('DOMContentLoaded', function () {
    var cats = Array.prototype.slice.call(document.querySelectorAll('.mp-navcat'));
    if (!cats.length) return;
    function closeAll(except) {
        cats.forEach(function (d) { if (d !== except) d.open = false; });
    }
    cats.forEach(function (d) {
        d.addEventListener('toggle', function () { if (d.open) closeAll(d); });
    });
    document.addEventListener('click', function (e) {
        if (!e.target.closest('.mp-navcat')) closeAll(null);
    });
    document.addEventListener('keydown', function (e) {
        if (e.key === 'Escape') closeAll(null);
    });
});

/* MCP sayfasi: site icinde token uretme */
document.addEventListener('DOMContentLoaded', function () {
    var btn = document.getElementById('createTokenBtn');
    var days = document.getElementById('tokenDays');
    var result = document.getElementById('tokenResult');
    var value = document.getElementById('tokenValue');
    var err = document.getElementById('tokenError');
    var copyBtn = document.getElementById('copyTokenBtn');
    if (!btn) return;

    btn.addEventListener('click', async function () {
        btn.disabled = true;
        btn.textContent = 'Oluşturuluyor...';
        if (err) err.classList.add('hidden');
        try {
            var res = await fetch('/mcp/token', {
                method: 'POST',
                headers: {
                    'Content-Type': 'application/json',
                    'X-CSRF-Token': btn.getAttribute('data-csrf') || ''
                },
                body: JSON.stringify({ days: parseInt(days && days.value || '30', 10) })
            });
            var data = await res.json();
            if (!res.ok || !data.token) throw new Error(data.error || 'token_failed');
            if (value) value.textContent = data.token;
            if (result) result.classList.remove('hidden');
        } catch (e) {
            if (err) {
                err.textContent = 'Token oluşturulamadı: ' + e.message;
                err.classList.remove('hidden');
            }
        } finally {
            btn.disabled = false;
            btn.textContent = 'Token Oluştur';
        }
    });

    if (copyBtn && value) copyBtn.addEventListener('click', async function () {
        try { await navigator.clipboard.writeText(value.textContent); copyBtn.textContent = 'Kopyalandı!'; }
        catch (e) { copyBtn.textContent = 'Kopyalama başarısız'; }
        setTimeout(function () { copyBtn.textContent = 'Kopyala'; }, 1800);
    });
});

/* Urun detay: karsilastirma listesi (yerel) */
document.addEventListener('DOMContentLoaded', function () {
    var btn = document.querySelector('[data-compare-add]');
    var label = document.getElementById('compareAdded');
    if (!btn) return;
    btn.addEventListener('click', function () {
        try {
            var id = btn.getAttribute('data-compare-add');
            var list = JSON.parse(localStorage.getItem('trendcord-compare') || '[]');
            if (list.indexOf(id) === -1) list.push(id);
            localStorage.setItem('trendcord-compare', JSON.stringify(list.slice(-10)));
            fetch('/compare-list/add', {method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify({product_id:id})}).catch(()=>{});
            if (label) label.classList.remove('hidden');
        } catch (e) {}
    });
});
