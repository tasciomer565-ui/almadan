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

## 2. Render ortam değişkenleri — eksikleri tamamla
Render/Vercel CLI oturumu olmadığı için üretimdeki değerleri karşılaştıramadım. Render → servis → **Environment** bölümünde aşağıdakilerin **tanımlı** olduğunu kontrol et. Değerleri bana gönderme.

| Değişken | Yoksa ne olur |
|---|---|
| `SUPABASE_URL`, `SUPABASE_SERVICE_KEY`, `SUPABASE_JWT_SECRET` | Veri yerel JSON'a yazılır ve her deploy'da sıfırlanır; oturumlar doğrulanamaz |
| `CRON_SECRET` | Bütün `/cron/*` uçları 401 döner (GitHub Actions'taki secret ile aynı olmalı) |
| `CSRF_SECRET` | Her yeniden başlatmada formlar 403 verir (yedek olarak `CRON_SECRET` kullanılıyor) |
| `ADMIN_DEBUG_SECRET` | Admin paneli 503 döner |
| `SCRAPINGBEE_API_KEY` | Çoğu mağaza engelliyor, sonuçlar azalır |
| **`UPSTASH_REDIS_REST_URL`, `UPSTASH_REDIS_REST_TOKEN`** | **Proxy kredi bütçesi bellekte tutulur ve her uyanmada sıfırlanır; proxy limiti sorununun asıl çözümü bu** (upstash.com → ücretsiz Redis → REST API sekmesi) |

- Önerilen: `OCR_SPACE_API_KEY` (fiş/barkod OCR), `SENTRY_DSN`, `AFFILIATE_*` (#98), `VAPID_*` (push bildirimleri), `SMTP_*` (bülten).
- Üretimde **asla** tanımlanmaması gereken: `VISION_MOCK`.
- Rastgele değer üretmek için: `python -c "import secrets; print(secrets.token_urlsafe(48))"`
- Tam liste ve açıklamaları: `.env.example`.

## 3. Alan adı (almadan.app) — yenilemeyi kontrol et
- **Bitiş tarihi:** 18 Haziran 2027 (kayıt: 18.06.2026). Kaynak: `.app` kayıt kuruluşunun herkese açık RDAP kaydı.
- **DNS:** Squarespace (`nse1–4.squarespacedns.com`). `www` adresi `almadan.onrender.com`'a CNAME ile yönleniyor.
- **Yapman gereken:** Squarespace Domains panelinde **otomatik yenilemenin açık** olduğunu ve kartın geçerli olduğunu kontrol et. Takvimine 1 Haziran 2027 için hatırlatma ekle.
- **SSL:** `almadan.app` ve `www` için Google Trust Services sertifikası, bitişi 9 Mart 2027. Render otomatik yeniliyor; işlem gerekmiyor.

## 4. Uptime izleme (UptimeRobot veya BetterStack — ücretsiz plan yeterli)
Aşağıdaki 3 izlemeyi 5 dakika aralıkla ekle, uyarıyı `info@almadan.app` adresine yönlendir:

| URL | Kural |
|---|---|
| `https://www.almadan.app/health` | HTTP 200 **ve** gövdede `"status":"ok"` (keyword monitor). Hiçbir harici servisi çağırmıyor; canlıda ~0,3 sn |
| `https://www.almadan.app/` | HTTP 200, 10 sn zaman aşımı |
| `https://www.almadan.app/fiyat/abajur` | HTTP 200, 15 sn zaman aşımı (sitemap'teki gerçek bir sayfa) |

- `/health` ayrıca Render'ın uyku moduna karşı keep-alive işlevi görüyor.
- **Ölçüm (13.12.2026):** `/health` 0,30 sn, ana sayfa 0,30 sn.

## 5. KVKK — tebligat adresi (MERGE KAPISI)
- `public/static/gizlilik.html` → "Veri sorumlusu" bölümünde **Adres** satırı hâlâ `[DOLDURULACAK]`.
- Ad Soyad (Ömer Taşcı) yazıldı, VERBİS satırı kaldırıldı, e-posta info@almadan.app.
- Açık tebligat adresini ilettiğinde güncellenecek. Bu satır dolmadan `main`'e merge yapılmayacak.

## 6. GitHub push yetkisi
- Depo `tasciomer565-ui/almadan`. Bu bilgisayardaki gh'de **aktif hesap `tasciomer566-hue`** ve bu hesabın depoya yazma yetkisi yok (push 403).
- Depo sahibi hesap (`tasciomer565-ui`) gh'de oturum açmış ama aktif değil.
- **Seçenekler:**
  - Terminalde aktif hesabı değiştir: `gh auth switch --user tasciomer565-ui`
  - Ya da `tasciomer566-hue` hesabına depoda yazma yetkisi ver: GitHub → Settings → Collaborators.

## 7. Gerçek telefonda 2 dakikalık test (otomatik test edilemeyenler)
Tarayıcı paneli kameraya ve service worker'a izin vermediği için şunlar gerçek cihazda denenmeli:
1. **Kamera:** "Barkod Tara"ya bas → kamera izni iste → izin ver → bir ürün barkodu okut (örn. Coca-Cola 330 ml kutusu).
2. **İzin reddi:** Kamera iznini reddet → "Kamera erişimi yok" uyarısı ve manuel giriş / fotoğraf yükleme seçenekleri görünmeli. Bu akış otomatik testte doğrulandı.
3. **PWA:** Chrome menüsü → "Ana ekrana ekle" → uygulamayı aç → uçak modunda tekrar aç (önbellekten açılmalı).

## E2E sonuçları (13.12.2026, yerel, 390×844 ve 412×915)
| Akış | Sonuç |
|---|---|
| JS hatası / 5xx | 85 istekte 0 adet 5xx, yakalanmamış JS hatası yok. Not: panel service worker kaydına izin vermiyor; canlı sitede de aynı, uygulama hatası değil |
| Keşfet sekmeleri | ✅ Düzeltildi: "Geçmiş" sekmesi yeni kullanıcıda boş ekran gösteriyordu; boş durum mesajı + `role=tab` / `aria-selected` eklendi |
| Barkod | ✅ Yalnız tıklayınca açılıyor. Kamera yoksa manuel giriş ve fotoğraf yedeği çalışıyor. **Düzeltildi:** veritabanındaki eski yanlış tohum kaydı ("Coca-Cola 1 L") ve sonuçlara karışan aromalı ürünler (Vanilla/Cherry) |
| Fiş doğrulama tablosu | ✅ Düzeltildi: mobilde ürün adı sütunu 2 harfe iniyordu; kart düzenine geçildi, iOS'un otomatik yakınlaştırmasını önlemek için 16 px giriş yazısı |
| PNG paylaşım kartı | ✅ 1080×1080 PNG (~900 KB) hatasız üretildi |
| `/fiyat/gri-kasik` | ✅ "1 milyar" yok, aralık 119–1.799 ₺, canlı arama çalışıyor. **Düzeltildi:** "Tüm Sonuçları Gör" sorguyu taşımıyordu (`/` → `/ara?q=…`) |
| `/rehber` + 5 rehber | ✅ 200, canonical, JSON-LD (Article+FAQ+Breadcrumb). ⚠️ İçerikler kısa (252–376 kelime); AdSense için 800+ kelimeye genişletilmeli |
| CSRF | ✅ Düzeltildi: sekme 2 saatten uzun açık kalınca ilk POST 403 alıp sessizce başarısız oluyordu; istemci artık tek seferlik otomatik yenileme yapıyor |
