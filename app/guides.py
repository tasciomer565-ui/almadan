"""Özgün Türkçe alışveriş rehberleri (audit #46).

AdSense onayı ve organik otorite için her biri derinlikli, somut hesaplama
örnekleri, kontrol listeleri ve SSS içeren 5 özgün rehber sayfası (`/rehber/{slug}`).
"""
from __future__ import annotations

import html as _html
import json as _json
from dataclasses import dataclass


@dataclass(frozen=True)
class GuideSection:
    heading: str
    paragraphs: tuple[str, ...]
    bullets: tuple[str, ...] = ()


@dataclass(frozen=True)
class ShoppingGuide:
    slug: str
    title: str
    eyebrow: str
    description: str
    read_minutes: int
    published_at: str
    updated_at: str
    intro: str
    sections: tuple[GuideSection, ...]
    checklist: tuple[str, ...]
    faq: tuple[tuple[str, str], ...]
    related_links: tuple[tuple[str, str], ...]


SHOPPING_GUIDES: tuple[ShoppingGuide, ...] = (
    ShoppingGuide(
        slug="sahte-indirim-nasil-anlasilir",
        title="Sahte İndirim (Şişirilmiş Eski Fiyat) Nasıl Anlaşılır?",
        eyebrow="FİYAT ANALİZİ REHBERİ",
        description="Kampanya dönemlerinde üstü çizili sahte indirimleri, piyasa medyanı ve 30-90 günlük fiyat geçmişiyle yakalamanın pratik yolları.",
        read_minutes=6,
        published_at="2026-12-13",
        updated_at="2026-12-13",
        intro=(
            "Büyük indirim dönemlerinde aynı ürünün bir mağazada '%45 İndirim' etiketiyle, başka bir mağazada "
            "ise indirimsiz olarak daha ucuza satıldığını sıkça görürsün. Satıcılar kampanya öncesi liste fiyatını "
            "yukarı çekip hemen ardından eski fiyata indirerek sahte bir fırsat algısı oluşturabilir. Bu rehberde "
            "gerçek indirim ile şişirilmiş etiketi 30 saniyede ayırt etmenin matematiksel ve pratik yöntemlerini bulacaksın."
        ),
        sections=(
            GuideSection(
                heading="1. Üstü Çizili Fiyatı Piyasa Medyanıyla Kıyasla",
                paragraphs=(
                    "Tek bir mağazanın gösterdiği 'eski fiyat' çoğu zaman üreticinin tavsiye edilen satış fiyatı veya "
                    "satıcının kendi belirlediği yüksek bir çıpadır. Doğru referans noktası, aynı ürünün aynı gün en az "
                    "3 farklı mağazadaki satış fiyatlarının ortancasıdır (medyanı).",
                    "Örneğin 128 GB bir akıllı telefon 4 farklı mağazada 48.900 ₺, 49.400 ₺, 49.800 ₺ ve 50.200 ₺'ye "
                    "satılıyorsa piyasa medyanı ~49.600 ₺'dir. Bir satıcı '62.000 ₺ yerine 49.900 ₺ (%20 indirim)' "
                    "yazıyorsa bu gerçek bir indirim değil, piyasa medyanının üstünde normal bir fiyattır.",
                ),
                bullets=(
                    "Üstü çizili fiyat piyasa medyanının %15-20'den fazla üzerindeyse ve güncel fiyat medyana yakınsa etiket şişirilmiştir.",
                    "Gerçek fırsat, güncel satış fiyatının piyasa medyanının belirgin biçimde (%8 ve üzeri) altında olmasıyla ölçülür.",
                    "Aynı ürünün aksesuarını, yenilenmiş (refurbished) sürümünü veya düşük kapasiteli modelini karşılaştırma dışına çıkar.",
                ),
            ),
            GuideSection(
                heading="2. 30 ve 90 Günlük Fiyat Geçmişine Bak",
                paragraphs=(
                    "Kasım indirimleri, bayram kampanyaları ve okula dönüş dönemlerinden 2–3 hafta önce fiyatların "
                    "kademeli olarak yükseldiği görülür. 30 günlük ve 90 günlük grafik, bugünkü fiyatın gerçekten "
                    "dönemsel bir dip mi yoksa bir hafta önceki zamlı fiyatın geri çekilmesi mi olduğunu net gösterir.",
                ),
                bullets=(
                    "Son 30 günün en düşük fiyatıyla bugünkü fiyat arasında %5'ten az fark varsa fiyat makul seviyededir.",
                    "Ürün son 14 günde aniden %20 zamlanıp sonra %15 indirilmişse beklemek daha mantıklıdır.",
                    "Fiyat takibi (radar) kurup hedef fiyatını yazarak acele karar vermekten kurtulabilirsin.",
                ),
            ),
            GuideSection(
                heading="3. Sepet İndirimi ve Kargo Tuzağını Hesapla",
                paragraphs=(
                    "Bazı kampanyalar ürün fiyatını düşük gösterip kargo ücretini veya minimum sepet tutarını yükselterek "
                    "farkı kapatır. Her zaman ödeme adımına gelmeden önceki toplam tutarı (ürün + kargo − gerçek kupon/puan) "
                    "karşılaştır.",
                ),
            ),
        ),
        checklist=(
            "Aynı ürünün en az 3 farklı mağazadaki güncel satış fiyatını kontrol et.",
            "Üstü çizili indirim yüzdesini değil, piyasa medyanına göre farkı baz al.",
            "Model kodu, depolama/gramaj ve garanti türünün birebir aynı olduğundan emin ol.",
            "Acil değilse hedef fiyat alarmı kur ve 1-2 hafta izle.",
        ),
        faq=(
            ("Yüzde 40 indirim yazan bir ürün gerçekten ucuz mudur?", "Her zaman değil. İndirim yüzdesi satıcının yazdığı eski fiyata göre hesaplanır; gerçek avantajı anlamak için diğer mağazaların medyan fiyatına ve geçmiş fiyat grafiğine bakmak gerekir."),
            ("Almadan sahte indirimi nasıl tespit eder?", "Almadan aynı ürünün farklı mağazalardaki güncel fiyatlarının medyanını hesaplar; üstü çizili fiyat medyanın belirgin üstünde şişirilmiş ve güncel fiyat medyandan ucuz değilse uyarı etiketi gösterir."),
        ),
        related_links=(
            ("Fiyat Rekortmenleri (Gerçek Düşüşler)", "/rekortmenler"),
            ("Market Birim Fiyat Hesaplama Rehberi", "/rehber/market-birim-fiyat-hesaplama"),
            ("Elektronik Garanti ve Fiyat Geçmişi Rehberi", "/rehber/elektronik-garanti-ve-fiyat-gecmisi"),
        ),
    ),
    ShoppingGuide(
        slug="market-birim-fiyat-hesaplama",
        title="Market Alışverişinde Birim Fiyat (₺/kg, ₺/L, ₺/yaprak) Hesaplama Rehberi",
        eyebrow="MARKET & BÜTÇE REHBERİ",
        description="Gramaj oyunlarına (shrinkflation) yakalanmadan süt, sıvı yağ, deterjan ve tuvalet kağıdında en ekonomik paketi birim fiyatla seç.",
        read_minutes=6,
        published_at="2026-12-13",
        updated_at="2026-12-13",
        intro=(
            "Raflarda 'Ekonomik Boy' veya 'Aile Paketi' yazan büyük ambalajlar her zaman daha ucuz değildir. "
            "Ayrıca son yıllarda sıklaşan gramaj küçültme (ör. 1000 g yerine 850 g veya 5 L yerine 4,5 L) yüzünden "
            "etiket fiyatına bakarak karar vermek bütçeyi sessizce eritir. Tek güvenilir ölçüt birim fiyattır."
        ),
        sections=(
            GuideSection(
                heading="1. Kategoriye Göre Doğru Birim Nasıl Seçilir?",
                paragraphs=(
                    "Her ürün grubunun kendi doğal karşılaştırma birimi vardır. Farklı markaların paket ağırlıkları "
                    "veya adet sayıları değiştiği için tüm teklifleri aynı ortak paydaya çevirmelisin.",
                ),
                bullets=(
                    "Sıvı ürünler (süt, ayçiçek yağı, zeytinyağı, sıvı sabun): ₺ / Litre (L).",
                    "Kuru gıda ve temizlik tozları (çay, peynir, makarna, toz deterjan): ₺ / Kilogram (kg).",
                    "Bulaşık kapsülü, bebek bezi, yumurta, ıslak mendil: ₺ / Adet.",
                    "Tuvalet kağıdı ve kağıt havlu: Yalnızca rulo sayısı değil, kat sayısı ve ₺ / Yaprak veya rulo başı maliyet.",
                    "Çamaşır deterjanı ve yumuşatıcı: Paket gramajından çok ₺ / Yıkama sayısı.",
                ),
            ),
            GuideSection(
                heading="2. Büyük Paket Her Zaman Daha Ucuz mu?",
                paragraphs=(
                    "Örnek bir senaryoda 1 litrelik ayçiçek yağı kampanyada 69 ₺ iken 5 litrelik teneke 375 ₺ olabilir. "
                    "Birim fiyata çevirdiğinde 1 L paket 69,00 ₺/L, 5 L teneke ise 75,00 ₺/L'ye gelir — küçük paketten "
                    "5 adet almak 30 ₺ daha avantajlıdır. Tersi de sık olur; özellikle bebek bezi ve bulaşık tabletinde "
                    "çoklu paketler adet başı maliyeti %25–35 düşürebilir.",
                ),
            ),
            GuideSection(
                heading="3. Koli ve Çoklu Paketlerde Dikkat Edilmesi Gerekenler",
                paragraphs=(
                    "Online aramalarda '6x1 L' veya '12'li paket' ürünlerin toplam fiyatı tekli ürüne göre yüksek görünür "
                    "ancak birim fiyat sıralaması yaptığında gerçek avantaj ortaya çıkar. Yine de son kullanma tarihini "
                    "ve evde saklama koşullarını hesaba kat: tüketemeyeceğin bir gıdayı ucuza almak tasarruf değildir.",
                ),
            ),
        ),
        checklist=(
            "Market aramalarında sıralamayı 'Birim Fiyat (En Ucuz)' seçeneğine al.",
            "Etiketteki 450 g / 850 g / 4,5 L gibi ara gramajlara dikkat et.",
            "Deterjanda kilogram yerine yıkama sayısına, kağıt ürünlerinde rulo ve yaprak sayısına bak.",
            "Çoklu paketlerde son kullanma tarihini ve saklama alanını kontrol et.",
        ),
        faq=(
            ("Birim fiyat nasıl hesaplanır?", "Toplam ürün fiyatını ürünün net miktarına (litre, kilogram, adet veya yıkama sayısı) bölerek bulunur. Örneğin 900 g peynir 270 ₺ ise 270 / 0,9 = 300 ₺/kg olur."),
            ("Almadan birim fiyatı otomatik hesaplıyor mu?", "Evet. Almadan ürün başlıklarındaki L, ml, kg, gr, adet, yaprak, rulo ve yıkama bilgilerini ayrıştırıp kart üzerinde birim fiyatı gösterir ve birim fiyata göre sıralama sunar."),
        ),
        related_links=(
            ("Market & Gıda Kategorisi", "/kategori/market"),
            ("Sahte İndirim Nasıl Anlaşılır?", "/rehber/sahte-indirim-nasil-anlasilir"),
            ("Akıllı Sepet ve Bütçe Planlama", "/rehber/akilli-sepet-ve-butce-planlama"),
        ),
    ),
    ShoppingGuide(
        slug="elektronik-garanti-ve-fiyat-gecmisi",
        title="Elektronikte Resmi Distribütör vs İthalatçı Garantisi ve Fiyat Geçmişi Kontrolü",
        eyebrow="TEKNOLOJİ ALIŞVERİŞ REHBERİ",
        description="Telefon, kulaklık, oyun konsolu ve küçük ev aletlerinde garanti türü farkını, yenilenmiş cihaz tuzaklarını ve model kodu doğrulamasını öğren.",
        read_minutes=7,
        published_at="2026-12-13",
        updated_at="2026-12-13",
        intro=(
            "Elektronik kategorisinde iki ilan arasında %15–25 fiyat farkı gördüğünde bunun nedeni her zaman "
            "cömert bir indirim değildir. Garanti türü (resmi Türkiye distribütörü vs ithalatçı garantisi), "
            "ürünün yenilenmiş/teşhir olması veya model numarasındaki tek bir harf farkı fiyatı kökten değiştirir."
        ),
        sections=(
            GuideSection(
                heading="1. Resmi Distribütör Garantisi ile İthalatçı Garantisi Farkı",
                paragraphs=(
                    "Resmi Türkiye garantili ürünlerde (ör. Apple Türkiye, Samsung Türkiye, Sony Eurasia veya yetkili "
                    "distribütör) marka genelindeki yetkili servis ağı hizmet verir. İthalatçı garantili ürünler ise "
                    "ürünü Türkiye'ye getiren ithalatçı firmanın anlaşmalı teknik servisleri tarafından desteklenir.",
                    "İthalatçı garantili ürünler genellikle %8–20 daha ucuzdur; ancak servis ağı, yedek parça süresi "
                    "ve yazılım/priz uyumu açısından satın almadan önce satıcı puanını ve garanti belgesi koşullarını "
                    "mutlaka incelemek gerekir.",
                ),
                bullets=(
                    "Almadan arama sonuçlarında 'Resmi Garanti' ve 'İthalatçı Garantili' rozetlerini ayrı ayrı görebilirsin.",
                    "'Sadece resmi garantili' filtresiyle yalnızca resmi distribütör ilanlarını kıyaslayabilirsin.",
                ),
            ),
            GuideSection(
                heading="2. Yenilenmiş (Refurbished) ve Teşhir Ürünleri Ayırt Et",
                paragraphs=(
                    "Özellikle akıllı telefon ve dizüstü bilgisayarlarda piyasanın %30 altında görünen ilanların büyük "
                    "bölümü 'Yenilenmiş (A/B Kalite)', 'Yenilio' veya 'Teşhir' cihazlardır. Bu cihazlar bütçe dostu "
                    "olabilir ama sıfır kapalı kutu cihazlarla aynı fiyat havuzunda kıyaslanmamalıdır.",
                ),
            ),
            GuideSection(
                heading="3. Model Kodu ve Kapasite Eşleştirmesi",
                paragraphs=(
                    "Aynı serideki 128 GB ve 256 GB telefonlar, DDR4 ve DDR5 RAM'ler veya PS5 Digital ve Diskli sürümler "
                    "farklı fiyat bandındadır. Arama yaparken mutlaka kapasite veya model kodunu (ör. 'iPhone 15 128 GB' "
                    "veya 'RTX 4060') birlikte yaz.",
                ),
            ),
        ),
        checklist=(
            "İlan başlığında 'Türkiye Garantili / Resmi Distribütör' ile 'İthalatçı Garantili' ayrımına bak.",
            "Sıfır ürün arıyorsan 'Yenilenmiş / Outlet / Teşhir' etiketli ilanları ele.",
            "Depolama (GB/TB), RAM ve nesil bilgisini model koduyla teyit et.",
            "Pahalı elektroniklerde almadan önce son 30-90 gün fiyat eğrisini kontrol et.",
        ),
        faq=(
            ("İthalatçı garantili telefon yasal mıdır?", "Evet, IMEI kaydı yapılmış ve faturalı ürünler yasaldır; ancak teknik servis hizmeti markanın resmi servisi yerine ithalatçı firmanın servisi üzerinden yürür."),
            ("Elektronik ürün alırken en uygun zaman ne zamandır?", "Yeni nesil model duyurulduktan sonraki 4–8 hafta ve büyük dönemsel kampanyalar genellikle gerçek dip fiyatların oluştuğu dönemlerdir; ancak mutlaka 90 günlük grafikle doğrulanmalıdır."),
        ),
        related_links=(
            ("Teknoloji Kategorisi", "/kategori/teknoloji"),
            ("Sahte İndirim Nasıl Anlaşılır?", "/rehber/sahte-indirim-nasil-anlasilir"),
            ("Mağazada Barkod ile Fiyat Karşılaştırma", "/rehber/magazada-barkod-ile-fiyat-karsilastirma"),
        ),
    ),
    ShoppingGuide(
        slug="magazada-barkod-ile-fiyat-karsilastirma",
        title="Fiziksel Mağazada Barkod (EAN-13 / 869) ile Anında Online Fiyat Karşılaştırma",
        eyebrow="BARKOD TARAMA REHBERİ",
        description="Market, kozmetik veya teknoloji mağazasında raf etiketindeki barkodu okutarak online fiyatlarla saniyeler içinde karşılaştırma rehberi.",
        read_minutes=5,
        published_at="2026-12-13",
        updated_at="2026-12-13",
        intro=(
            "Fiziksel bir mağazada eline aldığın şampuanın, küçük ev aletinin veya market ürününün raftaki "
            "fiyatının gerçekten iyi olup olmadığını anlamanın en hızlı yolu paket üzerindeki barkodu okutmaktır. "
            "Standart EAN-13 barkodu ürünün kimlik numarasıdır ve yanlış varyant/gramaj arama riskini ortadan kaldırır."
        ),
        sections=(
            GuideSection(
                heading="1. Hangi Barkodlar Evrensel Olarak Tanınır?",
                paragraphs=(
                    "Türkiye'de üretilen standart paketli ürünlerin barkodları 868 veya 869 ile başlayan 13 haneli "
                    "EAN-13 kodlarıdır. İthal ürünlerde ise 8 veya 12/13 haneli EAN/UPC kodları bulunur. Bu kodlar "
                    "gıda, içecek, kozmetik, temizlik, oyuncak ve elektronik kutularının neredeyse tamamında geçerlidir.",
                ),
                bullets=(
                    "Süpermarket, kozmetik (Gratis/Watsons/Rossmann), temizlik ve elektronik ürünleri EAN-13 ile tanınır.",
                    "Bazı giyim zincirlerinin (ör. butik veya kendi iç stok kodunu basan mağazalar) etiketleri mağaza içi SKU kullanır; bu ürünlerde ürün adını yazarak veya etiket fotoğrafı okutarak arama yapabilirsin.",
                    "Manav/kasap tartı barkodları yalnızca ağırlık ve yerel fiyat taşır, ürün kimliği içermez.",
                ),
            ),
            GuideSection(
                heading="2. Kamera Odaklamıyorsa Ne Yapmalısın?",
                paragraphs=(
                    "Mağaza spot ışıkları parlak ambalajlarda yansıma yapabilir. Bu durumda Almadan barkod panelindeki "
                    "3 alternatiften birini kullanabilirsin: barkodun altındaki 13 haneyi doğrudan arama kutusuna yazmak, "
                    "galeriden fotoğraf yüklemek veya barkod veritabanında yoksa ürün etiketini OCR ile okutmak.",
                ),
            ),
            GuideSection(
                heading="3. Kasa Fiyatı ile Online Fiyatı Adil Kıyasla",
                paragraphs=(
                    "Fiziksel mağazada ürünü hemen eline alırsın ve kargo ücreti ödemezsin. Online fiyat yalnızca birkaç "
                    "lira düşükse kargo ücreti avantajı silebilir; ancak %15–40 fark varsa (özellikle kozmetik, küçük ev "
                    "aleti ve çoklu market paketlerinde) online sipariş ciddi tasarruf sağlar.",
                ),
            ),
        ),
        checklist=(
            "Barkodu iyi ışıkta ve parlamadan kameraya hizala veya 13 haneyi doğrudan arama kutusuna yaz.",
            "Barkod sistemde henüz yoksa etiket fotoğrafı OCR veya ürün adı ile 1 kez tanımla.",
            "Online en ucuz fiyat ile raf fiyatı arasındaki farkı kargo eşiğiyle birlikte değerlendir.",
        ),
        faq=(
            ("Her barkodun kontrol hanesi var mıdır?", "Evet. EAN-8, EAN-13 ve UPC-A barkodlarının son hanesi matematiksel kontrol hanesidir (GTIN checksum). Eksik veya yanlış girilen rakamlar sistem tarafından anında uyarılır."),
            ("Kameram izinsiz açılır mı?", "Hayır. Almadan kamera iznini yalnızca sen 'Barkod' butonuna tıkladığında ister; tarama biter bitmez kamera tamamen kapatılır."),
        ),
        related_links=(
            ("Ana Sayfada Barkod Tara", "/"),
            ("Market Birim Fiyat Hesaplama", "/rehber/market-birim-fiyat-hesaplama"),
            ("Kozmetik Kategorisi", "/kategori/kozmetik"),
        ),
    ),
    ShoppingGuide(
        slug="akilli-sepet-ve-butce-planlama",
        title="Aylık Market Sepeti Optimizasyonu ve Fiş Takibiyle Bütçe Planlama",
        eyebrow="TASARRUF & BÜTÇE REHBERİ",
        description="Haftalık alışveriş listeni tek mağaza mı yoksa bölünmüş sepetle mi alman gerektiğini hesapla ve fiş takibiyle kendi kişisel enflasyonunu ölç.",
        read_minutes=6,
        published_at="2026-12-13",
        updated_at="2026-12-13",
        intro=(
            "Tek tek ürünlerde en ucuz mağazayı bulmak harika bir başlangıçtır; ama gerçek aile bütçesi "
            "tasarrufu sepet toplamında ve aylık harcama takibinde ortaya çıkar. Her ürün için ayrı mağazaya "
            "gitmek ya da ayrı kargo ödemek yerine akıllı sepet optimizasyonu ve fiş takibiyle düzenli bir sistem kurabilirsin."
        ),
        sections=(
            GuideSection(
                heading="1. Tek Mağaza mı, Bölünmüş Sepet mi?",
                paragraphs=(
                    "10 kalemlik bir market alışverişinde her kalemi en ucuz mağazadan ayrı ayrı almak kâğıt üzerinde "
                    "ucuz görünse de 3–4 farklı kargo ücreti veya zaman maliyeti avantajı eritebilir. Bu nedenle önce "
                    "'Tek Mağaza En Ucuz' toplamı ile 'Bölünmüş Sepet' toplamı arasındaki net farkı kıyasla.",
                ),
                bullets=(
                    "Net fark 100–150 ₺'nin altındaysa tek mağazadan toplu sipariş hem kargo hem zaman kazandırır.",
                    "Yüksek tutarlı temizlik/bebek/temel gıda stoklarında iki mağazaya bölmek sıkça %15–25 tasarruf sağlar.",
                ),
            ),
            GuideSection(
                heading="2. Fiş Tarama ile Kişisel Enflasyonunu Gör",
                paragraphs=(
                    "Resmi enflasyon sepeti yüzlerce kalemin ortalamasıdır; ancak senin evinin gerçek harcama artışı "
                    "tamamen kendi aldığın ürünlere bağlıdır. Alışveriş sonrası fişini tarayıp satırları doğrulayarak "
                    "kaydettiğinde aynı sütün, peynirin veya kahvenin geçen aya göre kaç lira arttığını net biçimde görürsün.",
                ),
            ),
            GuideSection(
                heading="3. Kart Puanı ve Kampanya Avantajını Net Fiyata Yansıt",
                paragraphs=(
                    "Kredi kartlarının market/elektronik puan kampanyaları doğru kullanıldığında sepet maliyetini "
                    "%3–10 daha aşağı çeker. Ancak puan kazanmak için gereksiz ürün eklememek ve kampanya alt/üst "
                    "sınırını net fiyat hesabına dahil etmek önemlidir.",
                ),
            ),
        ),
        checklist=(
            "Haftalık ihtiyaçlarını tek bir ortak alışveriş listesinde topla.",
            "Tek mağaza toplamı ile bölünmüş sepet toplamını kargo dahil karşılaştır.",
            "Aylık fişlerini kaydedip kategori dağılımını ve kişisel fiyat artışını izle.",
            "Tüketimi düzenli ürünlerde hedef fiyat takibi kur.",
        ),
        faq=(
            ("Fiş fotoğraflarım nasıl işlenir?", "Fiş görselinden mağaza, tarih ve ürün satırları çıkarılır; kaydetmeden önce düzenlenebilir tabloda her satırı kontrol edip düzeltebilirsin."),
            ("Hesap açmadan sepet ve takip kullanabilir miyim?", "Evet. Anonim cihaz kimliğiyle aynı tarayıcıda kullanabilirsin; cihazlar arası senkronizasyon ve e-posta bildirimleri için ücretsiz hesap oluşturabilirsin."),
        ),
        related_links=(
            ("Market Birim Fiyat Hesaplama", "/rehber/market-birim-fiyat-hesaplama"),
            ("Sahte İndirim Nasıl Anlaşılır?", "/rehber/sahte-indirim-nasil-anlasilir"),
            ("Fiyat Rehberi Dizini", "/fiyat-rehberi"),
        ),
    ),
)

GUIDES_BY_SLUG: dict[str, ShoppingGuide] = {g.slug: g for g in SHOPPING_GUIDES}


def render_guides_index_html(site_header_html: str, site_footer_html: str) -> str:
    cards = "".join(
        f'<a class="bp-feature" href="/rehber/{_html.escape(g.slug)}" style="text-decoration:none;color:inherit;">'
        f'<p style="font-size:11px;font-weight:800;letter-spacing:.06em;color:var(--green,#287a50);margin:0 0 6px;">{_html.escape(g.eyebrow)} · {g.read_minutes} dk okuma</p>'
        f'<h3>{_html.escape(g.title)}</h3>'
        f'<p>{_html.escape(g.description)}</p>'
        f'<span style="font-size:12.5px;font-weight:700;color:var(--green,#287a50);">Rehberi Oku →</span>'
        f'</a>'
        for g in SHOPPING_GUIDES
    )
    ld = _json.dumps({
        "@context": "https://schema.org",
        "@type": "CollectionPage",
        "name": "Alışveriş ve Fiyat Analizi Rehberleri — Almadan",
        "url": "https://www.almadan.app/rehber",
        "description": "Sahte indirim tespiti, market birim fiyat hesaplama, elektronik garanti kontrolü ve barkodla fiyat karşılaştırma rehberleri.",
        "inLanguage": "tr-TR",
    }, ensure_ascii=False).replace("</", "<\\/")

    return f"""<!doctype html>
<html lang="tr">
  <head>
    <meta charset="utf-8">
    <meta name="viewport" content="width=device-width, initial-scale=1">
    <meta name="theme-color" content="#121412">
    <script src="/static/consent.js"></script>
    <title>Alışveriş Rehberleri — Sahte İndirim, Birim Fiyat ve Barkod — Almadan</title>
    <meta name="description" content="Bilinçli alışveriş için hazırlanan 5 özgün Türkçe rehber: sahte indirim tespiti, birim fiyat hesaplama, elektronik garanti kontrolü, barkod tarama ve sepet bütçe planlama.">
    <link rel="canonical" href="https://www.almadan.app/rehber">
    <meta name="robots" content="index, follow">
    <link rel="stylesheet" href="/static/brand-pages.css?v=4">
    <script src="https://unpkg.com/lucide@0.468.0/dist/umd/lucide.min.js" defer></script>
    <script type="application/ld+json">{ld}</script>
  </head>
  <body>
    {site_header_html}
    <section class="bp-hero">
      <div class="bp-hero-inner">
        <p class="bp-eyebrow">BİLİNÇLİ ALIŞVERİŞ REHBERİ</p>
        <h1>Satın almadan önce bilmen gereken her şey</h1>
        <p class="bp-hero-copy">Sahte indirimleri yakalamak, birim fiyat hesaplamak, garanti türlerini ayırt etmek ve market bütçeni korumak için hazırlanmış özgün Türkçe rehberler.</p>
        <a class="bp-cta" href="/"><i data-lucide="scan-search"></i> Fiyat Karşılaştırmaya Başla</a>
      </div>
    </section>
    <main class="bp-main">
      <h2><i data-lucide="book-open"></i> Tüm Rehberler ({len(SHOPPING_GUIDES)})</h2>
      <div class="bp-feature-grid">{cards}</div>
    </main>
    {site_footer_html}
    <script>window.addEventListener('load', () => {{ if (window.lucide) lucide.createIcons(); }});</script>
  </body>
</html>"""


def render_guide_detail_html(guide: ShoppingGuide, site_header_html: str, site_footer_html: str) -> str:
    sections_html = []
    for sec in guide.sections:
        ps = "".join(f'<p class="bp-body">{_html.escape(p)}</p>' for p in sec.paragraphs)
        ul = ""
        if sec.bullets:
            lis = "".join(f'<li><i data-lucide="check"></i><span>{_html.escape(b)}</span></li>' for b in sec.bullets)
            ul = f'<ul class="bp-list">{lis}</ul>'
        sections_html.append(f'<h2>{_html.escape(sec.heading)}</h2>{ps}{ul}')

    checklist_html = "".join(
        f'<li><i data-lucide="check-circle-2"></i><span>{_html.escape(c)}</span></li>'
        for c in guide.checklist
    )
    faq_html = "".join(
        f'<div class="bp-card"><h3>{_html.escape(q)}</h3><p>{_html.escape(a)}</p></div>'
        for q, a in guide.faq
    )
    related_html = "".join(
        f'<a class="bp-chip" href="{_html.escape(href)}">{_html.escape(label)}</a>'
        for label, href in guide.related_links
    )
    ld = _json.dumps({
        "@context": "https://schema.org",
        "@graph": [
            {
                "@type": "Article",
                "headline": guide.title,
                "description": guide.description,
                "datePublished": guide.published_at,
                "dateModified": guide.updated_at,
                "inLanguage": "tr-TR",
                "author": {"@type": "Organization", "name": "Almadan"},
                "publisher": {"@type": "Organization", "name": "Almadan", "url": "https://www.almadan.app"},
                "mainEntityOfPage": f"https://www.almadan.app/rehber/{guide.slug}",
            },
            {
                "@type": "FAQPage",
                "mainEntity": [
                    {"@type": "Question", "name": q, "acceptedAnswer": {"@type": "Answer", "text": a}}
                    for q, a in guide.faq
                ],
            },
            {
                "@type": "BreadcrumbList",
                "itemListElement": [
                    {"@type": "ListItem", "position": 1, "name": "Ana Sayfa", "item": "https://www.almadan.app/"},
                    {"@type": "ListItem", "position": 2, "name": "Rehberler", "item": "https://www.almadan.app/rehber"},
                    {"@type": "ListItem", "position": 3, "name": guide.title, "item": f"https://www.almadan.app/rehber/{guide.slug}"},
                ],
            },
        ],
    }, ensure_ascii=False).replace("</", "<\\/")

    return f"""<!doctype html>
<html lang="tr">
  <head>
    <meta charset="utf-8">
    <meta name="viewport" content="width=device-width, initial-scale=1">
    <meta name="theme-color" content="#121412">
    <script src="/static/consent.js"></script>
    <title>{_html.escape(guide.title)} — Almadan</title>
    <meta name="description" content="{_html.escape(guide.description)}">
    <link rel="canonical" href="https://www.almadan.app/rehber/{_html.escape(guide.slug)}">
    <meta name="robots" content="index, follow">
    <meta property="og:type" content="article">
    <meta property="og:title" content="{_html.escape(guide.title)} — Almadan">
    <meta property="og:description" content="{_html.escape(guide.description)}">
    <meta property="og:url" content="https://www.almadan.app/rehber/{_html.escape(guide.slug)}">
    <meta property="og:image" content="https://www.almadan.app/static/icon-512.png">
    <link rel="stylesheet" href="/static/brand-pages.css?v=4">
    <script src="https://unpkg.com/lucide@0.468.0/dist/umd/lucide.min.js" defer></script>
    <script type="application/ld+json">{ld}</script>
  </head>
  <body>
    {site_header_html}
    <nav aria-label="Sayfa konumu" style="padding:16px 5vw 0;max-width:820px;margin:0 auto;font-size:13px;color:var(--ink-2);display:flex;gap:6px;flex-wrap:wrap;">
      <a href="/" style="color:var(--green);font-weight:600;text-decoration:none;">Ana Sayfa</a>
      <span aria-hidden="true">/</span>
      <a href="/rehber" style="color:var(--green);font-weight:600;text-decoration:none;">Rehberler</a>
      <span aria-hidden="true">/</span>
      <span>{_html.escape(guide.title)}</span>
    </nav>
    <section class="bp-hero">
      <div class="bp-hero-inner">
        <p class="bp-eyebrow">{_html.escape(guide.eyebrow)} · {guide.read_minutes} DK OKUMA</p>
        <h1>{_html.escape(guide.title)}</h1>
        <p class="bp-hero-copy">{_html.escape(guide.intro)}</p>
      </div>
    </section>
    <main class="bp-main">
      <span class="bp-updated"><i data-lucide="clock" style="width:13px;height:13px;"></i> Son güncelleme: {_html.escape(guide.updated_at)}</span>
      {"".join(sections_html)}
      <h2><i data-lucide="list-checks"></i> Hızlı Kontrol Listesi</h2>
      <ul class="bp-list">{checklist_html}</ul>
      <h2><i data-lucide="help-circle"></i> Sık Sorulan Sorular</h2>
      {faq_html}
      <h2><i data-lucide="compass"></i> İlgili Rehberler ve Sayfalar</h2>
      <div class="bp-chip-row">{related_html}</div>
      <a class="bp-cta bp-cta-block" href="/"><i data-lucide="scan-search"></i> Almadan'da Şimdi Karşılaştır</a>
    </main>
    {site_footer_html}
    <script>window.addEventListener('load', () => {{ if (window.lucide) lucide.createIcons(); }});</script>
  </body>
</html>"""
