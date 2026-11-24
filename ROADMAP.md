# Trendcord - Production Hardening Roadmap

Bu dosya, kapsamlı analiz sonucu belirlenen tüm güçlendirme adımlarını takip eder.

## Tamamlanan
- [x] Mimari temizlik: `apps/`, `docker/`, compose dosyaları kaldırıldı; tek stack (monolith).
- [x] Makefile monolith komutlarına güncellendi.
- [x] SQLite güçlendirme: WAL, busy_timeout=30s, synchronous=NORMAL, foreign_keys=ON, close().
- [x] Merkezi logging: `logging_setup.py` (rotating file + console).
- [x] `/health` endpoint eklendi.
- [x] `SECRET_KEY` ve `DISCORD_TOKEN` startup'ta zorunlu.
- [x] Scraper TLS doğrulaması açıldı (`verify=True`).
- [x] DB pagination: `get_all_products(limit, offset)` + `count_products()`.
- [x] Cloudflare Tunnel + trendcord systemd servisi (VM).

## Devam Eden / Planlanan

### 1. Observability
- [ ] `/metrics` endpoint (Prometheus format: request count, latency, DB locks, price loop duration).
- [ ] Structured JSON logging (structlog) ile request correlation id.
- [ ] Uptime/healthcheck entegrasyonu (Prometheus alertmanager veya basit cron).

### 2. Web performans
- [ ] N+1 Discord REST fan-out'ı kaldır (member/avatar cache).
- [ ] Sayfalama: `/servers`, `/users`, `/product` listelerinde limit/offset + UI.
- [ ] Sitemap'te `get_all_products()` yerine batched query.
- [ ] Async DB erişimi (aiosqlite) veya connection pool.

### 3. Bot UX
- [ ] Komut hata mesajlarını standartlaştır (ephemeral + embed).
- [ ] Rate limit / cooldown kullanıcıya bildir.
- [ ] `/yardım` komutunu kategorize et.
- [ ] Persistent view custom_id'lerini versiyonla.

### 4. Güvenlik
- [ ] `_csrf_secret()` fallback'ını kaldır; SECRET_KEY zorunlu (yapıldı) + rotation dokümante et.
- [ ] Scraper `verify=True` (yapıldı) + certifi bundle.
- [ ] Bot token'ı web katmanından izole et (service token).
- [ ] Input sanitization audit (Jinja autoescape doğrulama).

### 5. Test / CI
- [ ] Behavioral API testleri (pytest + httpx TestClient).
- [ ] Scraper parser unit testleri.
- [ ] DB concurrency testleri.
- [ ] CI'ye ruff + mypy + coverage ekle.
- [ ] Full requirements.txt install in CI.

### 6. DevOps
- [ ] Alembic migration runner (monolith için).
- [ ] Backup verification (restore test).
- [ ] Blue/green deploy (mevcut atomic swap yeterli, doğrulama ekle).

## Notlar
- `apps/` kaldırıldığı için v2 stack (Postgres/Next.js) artık yok; monolith güçlendirme yolu seçildi.
- DB geçişi (SQLite→Postgres) ayrı bir büyük iş; şu an SQLite güçlendirildi. Gerekirse ileride yapılabilir.