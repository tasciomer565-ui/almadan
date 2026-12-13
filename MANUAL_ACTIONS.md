# MANUAL_ACTIONS — sabah senin yapman gerekenler

Koddan tek başına çözülemeyen işler. Her madde: neden + net adımlar.

## ACİL

### 1. Bu dalı GitHub'a gönder ve PR aç (Claude'un hesabının repoya yazma izni yok)
- Dal: `fix/almadan-108-audit` (öncesinde `fix/arama-kalitesi-2026-12` commit'lerini de içerir).
- `gh auth switch -u tasciomer565-ui` sonra `git push -u origin fix/almadan-108-audit`, ardından PR aç; "Testler" CI'ı geçince main'e birleştir (Render otomatik yayınlar).

### 2. Alan adı yenileme (#67)
- almadan.app kayıt firmasında (registrar) otomatik yenilemenin açık, kartın geçerli olduğunu ve bitiş tarihini kontrol et; yedek kart ekle.

## Önemli

### 3. Proxy kredi bütçesi (ScrapingDog/ScrapingBee)
- Render ortam değişkeni: `PROXY_DAILY_CREDIT_BUDGET` (varsayılan 400/gün). Aylık kota / 30 civarına ayarla. JS render 5 kredi sayılır.
- `PROXY_RESPONSE_TTL` (sn, varsayılan 1800) aynı URL'nin tekrar ücretli çekilmesini engeller.
- Günlük kredi sayacı artık Upstash Redis'te (`proxy_credits|YYYY-MM-DD`, INCRBY) tutuluyor: Render yeniden başlasa da / birden çok worker olsa da bütçe aşılmaz. `UPSTASH_REDIS_REST_URL` + `UPSTASH_REDIS_REST_TOKEN` tanımlı değilse sayaç yalnız bellek içinde kalır (her yeniden başlatmada sıfırlanır) — Render'da tanımlı olduklarını kontrol et.
- Durum: `/api/v1/health/scrapers` (admin oturumuyla) → `proxy.credits_used_today`, `circuit_breaker.in_cooldown`.

### 4. Kampanya tablosunda tekrar önleme (#15)
- Kod tarafında tekilleştirme yapıldı. Kalıcı çözüm için Supabase'de (önce yedek al):
  `create unique index if not exists store_campaigns_uniq on store_campaigns (store_slug, lower(title), coalesce(valid_until::text,''));`
  Mevcut tekrarlar varsa index hata verir; önce `select store_slug, lower(title), count(*) from store_campaigns group by 1,2 having count(*)>1;` ile kontrol edip fazlalıkları arşivle.

### 5. Cloudflare arkasındaki mağazalar (#8, #9)
- Trendyol, Hepsiburada, Teknosa, A101 yurt dışı/datacenter IP'lerine Cloudflare engeli gösteriyor. Engeli aşma girişimi yapılmadı (etik/hukuki). Çözüm: resmî ortaklık (affiliate) ürün beslemeleri — Trendyol Partner, Hepsiburada Affiliate, Amazon PA-API (Amazon Associates), n11 Affiliate. Başvuru sonrası anahtarlar `.env`'e girilir.
- Yerel (TR) IP'den de 0 sonuç dönen mağazalar: beymen, watsons, koton, defacto, zara, ltb (12 sn), kinetix, tefal, koctas. Siteleri istemci tarafı (JS) render'a geçmiş; ücretli JS-render kredisi harcamamak için devre kesici bunları otomatik soğutuyor. İstersen bu mağazalar için resmî ürün beslemesi/affiliate API başvurusu yap.

### 6. Hata izleme servisi (#78)
- Kod artık yakalanmamış hataları `almadan.errors` logger'ına yazıyor ve son 50'yi `/api/admin/health/errors` (admin) gösteriyor. Sentry entegrasyonu kodda hazır (`app/observability.py`, artık global hata yakalayıcı da iletiyor). Render'da `SENTRY_DSN` tanımlı değilse Sentry'ye hiçbir şey gitmez: sentry.io'da (ücretsiz plan) proje açıp DSN'i Render ortam değişkeni olarak ekle.

### 7. AdSense yeniden başvuru (#34)
- İnce içerik temizliği yapıldı (boş mağaza/kupon/trend sayfaları noindex, şablon metinler kaldırıldı). Değişiklikler canlıya çıktıktan ve Google yeniden taradıktan sonra (~2-4 hafta) AdSense panelinden "İnceleme iste" adımını sen yapmalısın.
- Sitemap'i yeniden üret: `python scripts/generate_sitemap.py` (Supabase env'leriyle çalıştırılırsa kampanyasız mağazalar sitemap'ten düşer).

### 8. KVKK veri sorumlusu bilgileri (#81)
- `public/static/gizlilik.html` → "Veri sorumlusu" bölümündeki `[DOLDURULACAK]` alanlarını (unvan/ad soyad, adres, VERBİS durumu) gerçek bilgilerle doldur. Kişisel kimlik/adres bilgisi uydurulmadı.

### 9. Çerez onayı / CMP (#83)
- Koda Google Consent Mode v2 ile çalışan hafif onay bandı eklendi (`public/static/consent.js`; varsayılan reddedildi, onaysız kişiselleştirilmemiş reklam). AB/İngiltere trafiğin varsa Google, sertifikalı bir CMP istiyor: AdSense → Gizlilik ve mesajlaşma → "Avrupa düzenlemeleri" mesajını açabilirsin (bu durumda bizim bant TR ziyaretçiler için kalır).

### 10. Mağaza şube konumları (#56)
Sepet optimizasyonundaki "mağazaya uzaklık" değerleri sabit tablo + hash ile uyduruluyordu; kaldırıldı. Gerçek mesafe için mağaza zincirlerinin şube koordinatları gerekiyor (resmi şube bulucu API'leri, açık veri ya da Google Places API — anahtar gerektirir). Veri gelince `app/shopping.py:get_store_distance` doldurulup 81 il/ilçe seçici eklenebilir.

### 11. Kargo kuralları (#93)
`app/shopping.py:SHIPPING_RULES` (ve app.js'teki kopyası) genel ücretsiz kargo eşikleri; mağazalar sık değiştiriyor. Arayüz artık bunları "tahmini" diye gösteriyor ama değerlerin mağaza sitelerinden periyodik kontrolü gerekiyor.

### 12. Service worker değişikliği sonrası kontrol (#80)
SW artık kök kapsamdan (`/sw.js`) kaydoluyor; daha önce hiç kaydolmuyordu. Deploy sonrası gerçek bir telefonda: siteyi aç → birkaç saniye bekle → uçak modunda yeniden aç (ana sayfa açılmalı); bildirim açılmışsa test bildirimi gönder.

### 13. Yeni özellik ortam değişkenleri ve cron (Dalga A/B/C)
- **Resmi Affiliate Link Sarmalayıcı (#89, #98):** Partner başvuruları onaylandığında Render ortam değişkenlerine `AFFILIATE_TAG_AMAZON`, `AFFILIATE_TRENDYOL_ID`, `AFFILIATE_HEPSIBURADA_ID`, `AFFILIATE_N11_ID` değerlerini gir; tanımlı değilse URL'ler olduğu gibi kalır.
- **Barkod Etiket OCR Fallback (#75):** Render'da `OCR_SPACE_API_KEY` tanımlı olmalı; yoksa uç dürüst biçimde `503` döner.
- **Özellik Bayrakları (#108):** Üretim varsayılanları güvenlidir (WhatsApp onaysızsa gizli, sahte kargo rozeti kapalı). İstediğin bayrağı `FF_<BAYRAK_ADI>=1|0` ile anlık açıp kapatabilirsin (ör. `FF_WHATSAPP_NOTIFICATIONS=1`).
- **Ölü Link Temizleyici (#107):** İsteğe bağlı olarak GitHub Actions cron'una haftalık `POST https://www.almadan.app/cron/check-dead-links` (`X-Cron-Secret: $CRON_SECRET`) veya yerelde `python scripts/clean_dead_links.py --limit 50` ekleyebilirsin.
- **2. Faza Ertelenenler:** `#94` (Tarayıcı eklentisi MV3) ve `#95` (Telegram botu) plan gereği bu fazda açılmadı.
