# DEPLOY_HANDOFF — fix/almadan-108-audit

Bu dosyada yalnızca Claude'un teknik olarak yapamadığı, senin panelden yapman gereken adımlar var. Sırayla ilerle.

## 1. Supabase SQL Editor: release migration'ı çalıştır
- **Neden:** Yerelde `supabase` CLI, `psql` ve üretim Supabase anahtarı yok. Bu yüzden üretim şemasıyla karşılaştırma yapılamadı.
- **Adımlar:**
  1. Supabase Dashboard → SQL Editor → New query.
  2. `migrations/202612_almadan_108_audit_release.sql` dosyasının tamamını yapıştırıp **Run** de. Dosya tekrar çalıştırılabilir; veri silmez.
  3. Sondaki doğrulama sorgusunda bütün `*_ok` sütunları `true` olmalı.
     - `false` çıkan varsa ilgili eski migration'ı da çalıştır:
       - `product_cache` → `001`
       - `price_history` → `002`
       - `api_keys` → `016`
       - `vocabulary` → `supabase_vocabulary_migration.sql`
  4. `app_state` boyutunu not et. 5 MB'ı geçiyorsa bana bildir.
- **Bilgi:** Bu daldaki yeni özellikler (#79, #86, #97, #98, #102, #106) verilerini `app_state` içinde tutuyor; yeni tablo gerekmiyor.
- **Not:** `notification_orchestrator` bir `products` tablosunu okuyor, ama izleme listeleri `app_state` içinde. Bu tablo oluşturulmadı. Şu an davranış "boş liste": hata yok, ama bildirim taraması çalışmıyor. Ayrı bir iş olarak ele alınmalı.
