// ── Tembel kütüphane yükleme (chart.js / html5-qrcode) ──────────────────────
// İkisi de her sayfada değil, sadece gerçekten kullanıldıkları anda (Tasarrufum
// grafikleri, barkod tarama) gerekiyor -- eskiden <head>'de her sayfada
// indirilip 357 KiB "kullanılmayan JS" olarak PageSpeed'e takılıyordu.

const ALMADAN_LUCIDE_SRC = "https://unpkg.com/lucide@0.468.0/dist/umd/lucide.min.js";
const ALMADAN_ADSENSE_SRC = "https://pagead2.googlesyndication.com/pagead/js/adsbygoogle.js?client=ca-pub-8816248752189045";
window.__almadanAppScriptLoaded = true;

// initializeAlmadanApp() en basta applyTheme() cagiriyor -- bu iki sabit
// script'in daha asagisinda tanimliysa TDZ (temporal dead zone) hatasi
// veriyordu ("Cannot access '_MOON_SVG' before initialization"), tum
// karsilastirma formunu kirmisti. En basa tasindi.
const _SUN_SVG = '<svg xmlns="http://www.w3.org/2000/svg" width="19" height="19" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><circle cx="12" cy="12" r="4"/><path d="M12 2v2"/><path d="M12 20v2"/><path d="m4.93 4.93 1.41 1.41"/><path d="m17.66 17.66 1.41 1.41"/><path d="M2 12h2"/><path d="M20 12h2"/><path d="m6.34 17.66-1.41 1.41"/><path d="m19.07 4.93-1.41 1.41"/></svg>';
const _MOON_SVG = '<svg xmlns="http://www.w3.org/2000/svg" width="19" height="19" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M12 3a6 6 0 0 0 9 9 9 9 0 1 1-9-9Z"/></svg>';
const _AMOLED_SVG = '<svg xmlns="http://www.w3.org/2000/svg" width="19" height="19" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><circle cx="12" cy="12" r="10"/><path d="M12 2a10 10 0 0 0 0 20z" fill="currentColor" stroke="none"/></svg>';

function scheduleIdleTask(callback, timeout = 2500) {
  if ("requestIdleCallback" in window) {
    return window.requestIdleCallback(callback, { timeout });
  }
  return window.setTimeout(callback, Math.min(timeout, 1200));
}

function scheduleDeferredIdleTask(callback, delay = 7000, timeout = 2500) {
  return window.setTimeout(() => scheduleIdleTask(callback, timeout), delay);
}

(() => {
  let lucidePromise = null;
  let iconRefreshQueued = false;

  function refreshIconsWhenReady() {
    if (window.lucide?.__almadanStub) {
      iconRefreshQueued = true;
      window.__almadanLoadLucide();
      return;
    }
    if (window.lucide?.createIcons) {
      window.requestAnimationFrame(() => window.lucide.createIcons());
    }
  }

  window.__almadanLoadLucide = function __almadanLoadLucide(immediate = false) {
    if (window.lucide?.createIcons && !window.lucide.__almadanStub) {
      refreshIconsWhenReady();
      return Promise.resolve();
    }
    if (lucidePromise) return lucidePromise;

    lucidePromise = new Promise((resolve, reject) => {
      const load = () => {
        const existing = document.querySelector(`script[src="${ALMADAN_LUCIDE_SRC}"]`);
        const script = existing || document.createElement("script");
        if (!existing) {
          script.src = ALMADAN_LUCIDE_SRC;
          script.async = true;
          script.defer = true;
          document.head.appendChild(script);
        }
        script.addEventListener("load", () => {
          if (iconRefreshQueued && window.lucide?.createIcons) {
            iconRefreshQueued = false;
            window.requestAnimationFrame(() => window.lucide.createIcons());
          }
          resolve();
        }, { once: true });
        script.addEventListener("error", reject, { once: true });
      };
      if (immediate) load();
      else scheduleIdleTask(load, 1800);
    });
    return lucidePromise;
  };

  if (!window.lucide) {
    window.lucide = {
      __almadanStub: true,
      createIcons() {
        iconRefreshQueued = true;
        window.__almadanLoadLucide();
      },
    };
  }
})();

function loadAdsenseAfterFirstPaint() {
  if (window.__almadanAdsenseLoaded) return;
  const existing = document.querySelector('script[src*="pagead2.googlesyndication.com/pagead/js/adsbygoogle.js"]');
  if (existing) {
    window.__almadanAdsenseLoaded = true;
    return;
  }
  window.__almadanAdsenseLoaded = true;
  const script = document.createElement("script");
  script.async = true;
  script.crossOrigin = "anonymous";
  script.src = ALMADAN_ADSENSE_SRC;
  document.head.appendChild(script);
}

function scheduleAdsense() {
  const trigger = () => loadAdsenseAfterFirstPaint();
  ["pointerdown", "keydown", "touchstart", "scroll"].forEach((eventName) => {
    window.addEventListener(eventName, trigger, { once: true, passive: true });
  });
  const later = () => window.setTimeout(() => scheduleIdleTask(trigger, 5000), 30000);
  // Script load'dan sonra yüklenebiliyor; o durumda "load" bir daha gelmez.
  if (document.readyState === "complete") later();
  else window.addEventListener("load", later, { once: true });
}

function _loadScriptOnce(src) {
  return new Promise((resolve, reject) => {
    const existing = document.querySelector(`script[src="${src}"]`);
    if (existing) {
      if (existing.dataset.loaded === "1") return resolve();
      existing.addEventListener("load", () => resolve());
      existing.addEventListener("error", () => reject(new Error(`Yüklenemedi: ${src}`)));
      return;
    }
    const s = document.createElement("script");
    s.src = src;
    s.onload = () => { s.dataset.loaded = "1"; resolve(); };
    s.onerror = () => reject(new Error(`Yüklenemedi: ${src}`));
    document.head.appendChild(s);
  });
}

function ensureChartJs() {
  if (typeof Chart !== "undefined") return Promise.resolve();
  return _loadScriptOnce("https://cdn.jsdelivr.net/npm/chart.js");
}

function ensureHtml5Qrcode() {
  if (typeof Html5Qrcode !== "undefined") return Promise.resolve();
  return _loadScriptOnce("https://unpkg.com/html5-qrcode@2.3.8/html5-qrcode.min.js");
}

// ── Mağaza marka sistemi ─────────────────────────────────────────────────────
const STORE_BRANDS = {
  trendyol:      { name: "Trendyol",      color: "#f27a1a", bg: "rgba(242,122,26,0.08)",  emoji: "🟠" },
  hepsiburada:   { name: "Hepsiburada",   color: "#ff6000", bg: "rgba(255,96,0,0.08)",    emoji: "🔶" },
  amazon:        { name: "Amazon",        color: "#ff9900", bg: "rgba(255,153,0,0.08)",   emoji: "📦" },
  n11:           { name: "n11",           color: "#6f41c1", bg: "rgba(111,65,193,0.08)",  emoji: "🟣" },
  migros:        { name: "Migros",        color: "#e31e24", bg: "rgba(227,30,36,0.08)",   emoji: "🔴" },
  carrefoursa:   { name: "CarrefourSA",   color: "#003c91", bg: "rgba(0,60,145,0.08)",    emoji: "🔵" },
  a101:          { name: "A101",          color: "#e63a2e", bg: "rgba(230,58,46,0.08)",   emoji: "🏪" },
  bim:           { name: "BİM",           color: "#c0392b", bg: "rgba(192,57,43,0.08)",   emoji: "🏪" },
  sok:           { name: "ŞOK",           color: "#e74c3c", bg: "rgba(231,76,60,0.08)",   emoji: "🏪" },
  teknosa:       { name: "Teknosa",       color: "#0066cc", bg: "rgba(0,102,204,0.08)",   emoji: "💻" },
  mediamarkt:    { name: "MediaMarkt",    color: "#cc0000", bg: "rgba(204,0,0,0.08)",     emoji: "📺" },
  vatanbilgisayar: { name: "Vatan Bilgisayar",       color: "#e52a2a", bg: "rgba(229,42,42,0.08)",   emoji: "💻" },
  gratis:        { name: "Gratis",        color: "#e91e8c", bg: "rgba(233,30,140,0.08)",  emoji: "💄" },
  rossmann:      { name: "Rossmann",      color: "#c8002d", bg: "rgba(200,0,45,0.08)",    emoji: "💊" },
  supplementler: { name: "Supplementler", color: "#1a9c3e", bg: "rgba(26,156,62,0.08)",  emoji: "💪" },
  proteinocean:  { name: "ProteinOcean",  color: "#0077b6", bg: "rgba(0,119,182,0.08)",   emoji: "🌊" },
  lcwaikiki:     { name: "LC Waikiki",    color: "#e31837", bg: "rgba(227,24,55,0.08)",   emoji: "👗" },
  defacto:       { name: "DeFacto",       color: "#1a1a1a", bg: "rgba(26,26,26,0.06)",    emoji: "👕" },
  koton:         { name: "Koton",         color: "#c8a45a", bg: "rgba(200,164,90,0.08)",  emoji: "👚" },
  ikea:          { name: "IKEA",          color: "#0051a2", bg: "rgba(0,81,162,0.08)",    emoji: "🪑" },
  karaca:        { name: "Karaca",        color: "#8b1a1a", bg: "rgba(139,26,26,0.08)",   emoji: "🍳" },
  watsons:       { name: "Watsons",       color: "#00843d", bg: "rgba(0,132,61,0.08)",    emoji: "💚" },
  boyner:        { name: "Boyner",        color: "#e30613", bg: "rgba(227,6,19,0.08)",    emoji: "🛍️" },
  flo:           { name: "FLO",           color: "#ff6600", bg: "rgba(255,102,0,0.08)",   emoji: "👟" },
  decathlon:     { name: "Decathlon",     color: "#0082c3", bg: "rgba(0,130,195,0.08)",   emoji: "⚽" },
  mavi:          { name: "Mavi",          color: "#003087", bg: "rgba(0,48,135,0.08)",    emoji: "👖" },
  zara:          { name: "Zara",          color: "#000000", bg: "rgba(0,0,0,0.06)",        emoji: "🖤" },
  englishhome:   { name: "English Home",  color: "#8b4513", bg: "rgba(139,69,19,0.08)",   emoji: "🏠" },
  sokmarket:     { name: "ŞOK",           color: "#f7941d", bg: "rgba(247,148,29,0.08)",  emoji: "🏪" },
  temu:          { name: "Temu",          color: "#ff4747", bg: "rgba(255,71,71,0.08)",    emoji: "🛒", logo: "TM" },
  pazarama:      { name: "Pazarama",      color: "#ff6600", bg: "rgba(255,102,0,0.08)",    emoji: "🛒", logo: "PZ" },
  ciceksepeti:   { name: "Çiçeksepeti",   color: "#ff69b4", bg: "rgba(255,105,180,0.08)", emoji: "🌸", logo: "CS" },
  xiaomi:        { name: "Xiaomi",        color: "#ff6900", bg: "rgba(255,105,0,0.08)",    emoji: "📱", logo: "XI" },
  huawei:        { name: "Huawei",        color: "#cf0a2c", bg: "rgba(207,10,44,0.08)",    emoji: "📱", logo: "HW" },
  hp:            { name: "HP",            color: "#0096d6", bg: "rgba(0,150,214,0.08)",    emoji: "💻", logo: "HP" },
  lenovo:        { name: "Lenovo",        color: "#e2231a", bg: "rgba(226,35,26,0.08)",    emoji: "💻", logo: "LN" },
  evkur:         { name: "Evkur",         color: "#004b87", bg: "rgba(0,75,135,0.08)",     emoji: "🖥️", logo: "EK" },
  penti:         { name: "Penti",         color: "#e4003a", bg: "rgba(228,0,58,0.08)",     emoji: "👗", logo: "PT" },
  colins:        { name: "Colin's",       color: "#003087", bg: "rgba(0,48,135,0.08)",     emoji: "👖", logo: "CL" },
  twist:         { name: "Twist",         color: "#9b1b30", bg: "rgba(155,27,48,0.08)",    emoji: "👚", logo: "TW" },
  ltb:           { name: "LTB",           color: "#1a1a1a", bg: "rgba(26,26,26,0.06)",     emoji: "👖", logo: "LB" },
  modanisa:      { name: "Modanisa",      color: "#6b21a8", bg: "rgba(107,33,168,0.08)",   emoji: "👗", logo: "MN" },
  nike:          { name: "Nike",          color: "#111111", bg: "rgba(17,17,17,0.06)",      emoji: "👟", logo: "NK" },
  puma:          { name: "Puma",          color: "#ee0000", bg: "rgba(238,0,0,0.08)",       emoji: "🐆", logo: "PM" },
  newbalance:    { name: "New Balance",   color: "#cf192b", bg: "rgba(207,25,43,0.08)",    emoji: "👟", logo: "NB" },
  sportive:      { name: "Sportive",      color: "#f47920", bg: "rgba(244,121,32,0.08)",   emoji: "⚽", logo: "SV" },
  flormar:       { name: "Flormar",       color: "#e91e8c", bg: "rgba(233,30,140,0.08)",   emoji: "💄", logo: "FL" },
  goldenrose:    { name: "Golden Rose",   color: "#c8a415", bg: "rgba(200,164,21,0.08)",   emoji: "🌹", logo: "GR" },
  istikbal:      { name: "İstikbal",      color: "#e30613", bg: "rgba(227,6,19,0.08)",     emoji: "🛋️", logo: "IS" },
  bellona:       { name: "Bellona",       color: "#003366", bg: "rgba(0,51,102,0.08)",     emoji: "🛋️", logo: "BL" },
  madamecoco:    { name: "Madame Coco",   color: "#8b0000", bg: "rgba(139,0,0,0.08)",      emoji: "🏠", logo: "MC" },
  korkmaz:       { name: "Korkmaz",       color: "#cc0000", bg: "rgba(204,0,0,0.08)",      emoji: "🍳", logo: "KK" },
  kitapyurdu:    { name: "Kitapyurdu",    color: "#e07b00", bg: "rgba(224,123,0,0.08)",    emoji: "📚", logo: "KY" },
  dr:            { name: "D&R",           color: "#e30613", bg: "rgba(227,6,19,0.08)",     emoji: "📖", logo: "DR" },
  idefix:        { name: "İdefix",        color: "#f47920", bg: "rgba(244,121,32,0.08)",   emoji: "📚", logo: "IF" },
  bebek:          { name: "Bebek.com",      color: "#ff69b4", bg: "rgba(255,105,180,0.08)", logo: "BK" },
  ebebek:         { name: "e-bebek",         color: "#ff6600", bg: "rgba(255,102,0,0.08)",   logo: "EB" },
  toyzz:          { name: "Toyzz Shop",     color: "#e91e63", bg: "rgba(233,30,99,0.08)",   logo: "TZ" },
  tefal:          { name: "Tefal",          color: "#e30613", bg: "rgba(227,6,19,0.08)",    logo: "TF" },
  arnica:         { name: "Arnica",         color: "#004b87", bg: "rgba(0,75,135,0.08)",    logo: "AR" },
  arzum:          { name: "Arzum",          color: "#ff6900", bg: "rgba(255,105,0,0.08)",   logo: "AZ" },
  schafer:        { name: "Schafer",        color: "#1a1a1a", bg: "rgba(26,26,26,0.06)",    logo: "SC" },
  fakir:          { name: "Fakir",          color: "#0066cc", bg: "rgba(0,102,204,0.08)",   logo: "FK" },
  bosch:          { name: "Bosch",          color: "#e20015", bg: "rgba(226,0,21,0.08)",    logo: "BS" },
  evidea:         { name: "Evidea",         color: "#2e7d32", bg: "rgba(46,125,50,0.08)",   logo: "EV" },
  vivense:        { name: "Vivense",        color: "#ff5722", bg: "rgba(255,87,34,0.08)",   logo: "VV" },
  kelebek:        { name: "Kelebek",        color: "#e91e63", bg: "rgba(233,30,99,0.08)",   logo: "KL" },
  dogtas:         { name: "Doğtaş",         color: "#795548", bg: "rgba(121,85,72,0.08)",   logo: "DT" },
  bauhaus:        { name: "Bauhaus",        color: "#e30613", bg: "rgba(227,6,19,0.08)",    logo: "BH" },
  petlebi:        { name: "Petlebi",        color: "#4caf50", bg: "rgba(76,175,80,0.08)",   logo: "PL" },
  bigjoy:         { name: "BigJoy",         color: "#ff4500", bg: "rgba(255,69,0,0.08)",    logo: "BJ" },
  runnutrition:   { name: "Run Nutrition",  color: "#43a047", bg: "rgba(67,160,71,0.08)",   logo: "RN" },
  pierrecardin:   { name: "Pierre Cardin",  color: "#1a1a1a", bg: "rgba(26,26,26,0.06)",    logo: "PC" },
  itopya:         { name: "İtopya",         color: "#ff6600", bg: "rgba(255,102,0,0.08)",   logo: "IT" },
  casper:         { name: "Casper",         color: "#004b87", bg: "rgba(0,75,135,0.08)",    logo: "CP" },
  remzi:          { name: "Remzi Kitabevi", color: "#e65100", bg: "rgba(230,81,0,0.08)",    logo: "RK" },
  tazedirekt:     { name: "TazeDirekt",    color: "#2e7d32", bg: "rgba(46,125,50,0.08)",   logo: "TD" },
  bizimtoptan:    { name: "Bizim Toptan",   color: "#1565c0", bg: "rgba(21,101,192,0.08)",  logo: "BT" },
  tarimkredi:     { name: "Tarım Kredi",    color: "#388e3c", bg: "rgba(56,142,60,0.08)",   logo: "TK" },
  kutahyaporselen: { name: "Kütahya Porselen", color: "#8b0000", bg: "rgba(139,0,0,0.08)", logo: "KP" },
  beymen:          { name: "Beymen",         color: "#1a1a1a", bg: "rgba(26,26,26,0.06)",   logo: "BY" },
  vakko:           { name: "Vakko",          color: "#2c2c2c", bg: "rgba(44,44,44,0.06)",   logo: "VK" },
  network:         { name: "Network",        color: "#003087", bg: "rgba(0,48,135,0.08)",   logo: "NW" },
  philips:         { name: "Philips",        color: "#003087", bg: "rgba(0,48,135,0.08)",   logo: "PH" },
  farmasi:         { name: "Farmasi",        color: "#e91e63", bg: "rgba(233,30,99,0.08)",  logo: "FM" },
  dsmart:          { name: "D-Smart",        color: "#e30613", bg: "rgba(227,6,19,0.08)",   logo: "DS" },
  miniso:          { name: "Miniso",         color: "#e30613", bg: "rgba(227,6,19,0.08)",   logo: "MS" },
  action:          { name: "Action",         color: "#e53935", bg: "rgba(229,57,53,0.08)",  logo: "AC" },
  turkcell:        { name: "Turkcell",       color: "#005f9e", bg: "rgba(0,95,158,0.08)",   logo: "TC" },
  hopi:            { name: "Hopi",           color: "#ff4081", bg: "rgba(255,64,129,0.08)", logo: "HP" },
  pandora:         { name: "Pandora",        color: "#0c0c0c", bg: "rgba(12,12,12,0.06)",   logo: "PN" },
  altinyildiz:     { name: "Altınyıldız",    color: "#1a1a1a", bg: "rgba(26,26,26,0.06)",   logo: "AY" },
  derimod:         { name: "Derimod",        color: "#5d4037", bg: "rgba(93,64,55,0.08)",   logo: "DM" },
  lescon:          { name: "Lescon",         color: "#e53935", bg: "rgba(229,57,53,0.08)",  logo: "LC" },
  kinetix:         { name: "Kinetix",        color: "#0066cc", bg: "rgba(0,102,204,0.08)",  logo: "KX" },
  namet:           { name: "Namet",          color: "#c62828", bg: "rgba(198,40,40,0.08)",  logo: "NM" },
  dardanel:        { name: "Dardanel",       color: "#0d47a1", bg: "rgba(13,71,161,0.08)",  logo: "DD" },
  shein:           { name: "SHEIN",          color: "#222222", bg: "rgba(34,34,34,0.06)",   logo: "SH" },
  aliexpress:      { name: "AliExpress",     color: "#ff6000", bg: "rgba(255,96,0,0.08)",   logo: "AE" },
  hm:              { name: "H&M",            color: "#e50010", bg: "rgba(229,0,16,0.08)",   logo: "HM" },
  sephora:         { name: "Sephora",        color: "#1a1a1a", bg: "rgba(26,26,26,0.06)",   logo: "SP" },
  koctas:          { name: "Koçtaş",         color: "#e30613", bg: "rgba(227,6,19,0.08)",   logo: "KT" },
  adidas:          { name: "adidas",         color: "#000000", bg: "rgba(0,0,0,0.06)",       logo: "AD" },
  metro:           { name: "Metro",          color: "#003087", bg: "rgba(0,48,135,0.08)",   logo: "MT" },
  gamegaraj:       { name: "GameGaraj",      color: "#1a1a2e", bg: "rgba(26,26,46,0.08)",   logo: "GG" },
  ofissepeti:      { name: "Ofis Sepeti",    color: "#e65100", bg: "rgba(230,81,0,0.08)",   logo: "OS" },
  muzikdunyasi:    { name: "Müzik Dünyası",  color: "#6a1b9a", bg: "rgba(106,27,154,0.08)", logo: "MD" },
  reebok:          { name: "Reebok",         color: "#cc0000", bg: "rgba(204,0,0,0.08)",    logo: "RB" },
  bershka:         { name: "Bershka",        color: "#1a1a1a", bg: "rgba(26,26,26,0.06)",   logo: "BK" },
  ulker:           { name: "Ülker",          color: "#e53935", bg: "rgba(229,57,53,0.08)",  logo: "UK" },
  lego:            { name: "LEGO",           color: "#e3000b", bg: "rgba(227,0,11,0.08)",   logo: "LG" },
  epson:           { name: "Epson",          color: "#003087", bg: "rgba(0,48,135,0.08)",   logo: "EP" },
  sarar:           { name: "Sarar",          color: "#1a1a1a", bg: "rgba(26,26,26,0.06)",   logo: "SR" },
  damattween:      { name: "Damat Tween",    color: "#1a237e", bg: "rgba(26,35,126,0.08)",  logo: "DT" },
  yargici:         { name: "Yargıcı",        color: "#3e2723", bg: "rgba(62,39,35,0.08)",   logo: "YG" },
  sony:            { name: "Sony",           color: "#000000", bg: "rgba(0,0,0,0.06)",       logo: "SN" },
  lg:              { name: "LG",             color: "#a50034", bg: "rgba(165,0,52,0.08)",   logo: "LG" },
  canon:           { name: "Canon",          color: "#cc0000", bg: "rgba(204,0,0,0.08)",    logo: "CN" },
  oyundeposu:      { name: "Oyun Deposu",   color: "#1a1a2e", bg: "rgba(26,26,46,0.08)",   logo: "OD" },
  frigg:           { name: "Frigg",          color: "#7b1fa2", bg: "rgba(123,31,162,0.08)", logo: "FG" },
  asusrog:         { name: "Asus ROG",       color: "#cc0000", bg: "rgba(204,0,0,0.08)",    logo: "RG" },
  melodika:        { name: "Melodika",       color: "#00695c", bg: "rgba(0,105,92,0.08)",   logo: "ML" },
  ufukkirtasiye:   { name: "Ufuk Kırtasiye", color: "#1565c0", bg: "rgba(21,101,192,0.08)", logo: "UK" },
  evpet:           { name: "Evpet",          color: "#2e7d32", bg: "rgba(46,125,50,0.08)",  logo: "EP" },
  zopet:           { name: "Zopet",          color: "#e65100", bg: "rgba(230,81,0,0.08)",   logo: "ZP" },
  petbis:          { name: "Petbis",         color: "#6a1b9a", bg: "rgba(106,27,154,0.08)", logo: "PB" },
};

function addAffiliateTag(url, source) {
  if (!url) return url;
  try {
    const u = new URL(url);
    if (source === 'amazon' || u.hostname.includes('amazon.com.tr')) {
      u.searchParams.set('tag', '210214a-21');
    }
    return u.toString();
  } catch(e) { return url; }
}

// "Mağazaya Git" tıklaması -- şimdilik sadece arama geçmişine ekliyor
// (ürün tekrar önerilebilsin diye); ileride affiliate tıklama analitiği
// için bu hook noktası genişletilecek.
function trackStoreVisit(parsedOrProduct) {
  try {
    const title = parsedOrProduct && (parsedOrProduct.title || parsedOrProduct.product_title);
    if (title) saveToSearchHistory(title);
  } catch (e) { /* sessizce yut -- linki asla engellemesin */ }
}

function getStoreBrand(source) {
  const key = String(source || "").toLowerCase().replace(/\s+.*$/, "").replace(/[^a-z0-9]/g, "");
  return STORE_BRANDS[key] || { name: source || "Mağaza", color: "#287a50", bg: "rgba(40,122,80,0.08)", emoji: "🛒" };
}

// Scraper'in ham "source" degeri ("sokmarket", "karaca", "vivense") yerine
// kullaniciya gosterilecek magaza adi. STORE_BRANDS'te yoksa bas harfi buyuk.
function storeDisplayName(source) {
  const key = String(source || "").toLowerCase().replace(/\s+.*$/, "").replace(/[^a-z0-9]/g, "");
  if (STORE_BRANDS[key]) return STORE_BRANDS[key].name;
  const raw = String(source || "").trim();
  return raw ? raw.charAt(0).toLocaleUpperCase("tr-TR") + raw.slice(1) : "Mağaza";
}

function storeLogoHtml(source, size = 36) {
  const brand = getStoreBrand(source);
  const initial = brand.name.charAt(0).toUpperCase();
  return `<div style="width:${size}px;height:${size}px;border-radius:8px;background:${brand.bg};border:1.5px solid ${brand.color}44;display:flex;align-items:center;justify-content:center;font-size:${Math.round(size*0.44)}px;font-weight:900;color:${brand.color};flex-shrink:0;font-family:'Manrope',sans-serif;">${initial}</div>`;
}
// ─────────────────────────────────────────────────────────────────────────────

window.__almadanPanicModeActive = false;
window.__almadanErrorReportCount = 0;

/* Hata raporunu sunucuya gönder (oturum başına en fazla 5, sessizce) */
function reportClientError(kind, message, source, lineno) {
  try {
    if (window.__almadanErrorReportCount >= 5) return;
    window.__almadanErrorReportCount++;
    const payload = JSON.stringify({
      kind, message: String(message).slice(0, 500),
      source: String(source || "").slice(0, 200),
      lineno: lineno || 0,
      url: location.pathname,
      ua: navigator.userAgent.slice(0, 120),
    });
    if (navigator.sendBeacon) {
      navigator.sendBeacon("/api/client-error", new Blob([payload], { type: "application/json" }));
    } else {
      fetch("/api/client-error", { method: "POST", headers: { "Content-Type": "application/json" }, body: payload, keepalive: true }).catch(() => {});
    }
  } catch (_) { /* raporlama asla uygulamayı bozmasın */ }
}

window.onerror = function (message, source, lineno, colno, error) {
  const readable = `${message} @ ${String(source).split("/").pop()}:${lineno}:${colno}`;
  console.error("Almadan hata:", readable, error || "");
  reportClientError("error", message, source, lineno);

  if (window.__almadanPanicModeActive) {
    return true;
  }

  window.__almadanPanicModeActive = true;
  try {
    if (typeof window.showInitialLoadFallback === "function") {
      window.showInitialLoadFallback();
    }
  } catch (fallbackError) {
    console.error("Almadan kurtarma modu başlatılamadı:", fallbackError);
  } finally {
    window.setTimeout(() => {
      window.__almadanPanicModeActive = false;
    }, 1500);
  }

  return true;
};

window.addEventListener("unhandledrejection", function (event) {
  const reason = event.reason;
  const msg = reason && reason.message ? reason.message : String(reason);
  console.error("Almadan promise hatası:", msg, reason && reason.stack ? reason.stack.split("\n")[1] : "");
  reportClientError("unhandledrejection", msg, "", 0);
});

const state = {
  products: [],
  activeView: "discover",
  parsedProduct: null,
  deviceId: getOrCreateDeviceId(),
  auth: {
    enabled: false,
    authenticated: false,
    user: null,
  },
  cart: JSON.parse(localStorage.getItem("almadan_cart") || "[]"),
  sharedListId: null,
  sharedListVersion: 0,
  optimizerMode: "single",
  userLocation: "default",
  userCoords: null,
  maxDistance: 99999,
  theme: localStorage.getItem("almadan_theme") || "light",
  receipts: [],
  receiptSummary: null,
  pendingReceipt: null,
  charts: {},
};

let liveBarcodeScanner = null;
let liveBarcodeScannerRunning = false;
let liveBarcodeScanLocked = false;
let lastLiveBarcode = "";

const currency = new Intl.NumberFormat("tr-TR", {
  style: "currency",
  currency: "TRY",
  maximumFractionDigits: 2,
});

const productFallbackIcons = {
  trendyol: "shopping-bag",
  hepsiburada: "package",
  amazon: "boxes",
  n11: "store",
  gratis: "flower",
  rossmann: "flower-2",
  supplementler: "dumbbell",
  proteinocean: "droplet",
  vatanbilgisayar: "cpu",
  itopya: "monitor",
  karaca: "home",
  lcwaikiki: "shirt",
  defacto: "shirt",
  mediamarkt: "smartphone",
  teknosa: "tv",
  zara: "shirt",
  migros: "shopping-cart",
  boyner: "shirt",
  koton: "shirt",
  mavi: "shirt",
  bim: "shopping-cart",
  a101: "shopping-cart",
  sok: "shopping-cart",
  file: "shopping-cart",
  metro: "shopping-cart",
  carrefoursa: "shopping-cart",
  manual: "package-search",
};

function md5(str) {
  const RotateLeft = (lValue, iShiftBits) => (lValue << iShiftBits) | (lValue >>> (32 - iShiftBits));
  const AddUnsigned = (lX, lY) => {
    const lX8 = lX & 0x80000000;
    const lY8 = lY & 0x80000000;
    const lX4 = lX & 0x40000000;
    const lY4 = lY & 0x40000000;
    const lResult = (lX & 0x3FFFFFFF) + (lY & 0x3FFFFFFF);
    if (lX4 & lY4) return lResult ^ 0x80000000 ^ lX8 ^ lY8;
    if (lX4 | lY4) {
      if (lResult & 0x40000000) return lResult ^ 0xC0000000 ^ lX8 ^ lY8;
      return lResult ^ 0x40000000 ^ lX8 ^ lY8;
    }
    return lResult ^ lX8 ^ lY8;
  };
  const F = (x, y, z) => (x & y) | (~x & z);
  const G = (x, y, z) => (x & z) | (y & ~z);
  const H = (x, y, z) => x ^ y ^ z;
  const I = (x, y, z) => y ^ (x | ~z);
  const FF = (a, b, c, d, x, s, ac) => AddUnsigned(RotateLeft(AddUnsigned(a, AddUnsigned(AddUnsigned(F(b, c, d), x), ac)), s), b);
  const GG = (a, b, c, d, x, s, ac) => AddUnsigned(RotateLeft(AddUnsigned(a, AddUnsigned(AddUnsigned(G(b, c, d), x), ac)), s), b);
  const HH = (a, b, c, d, x, s, ac) => AddUnsigned(RotateLeft(AddUnsigned(a, AddUnsigned(AddUnsigned(H(b, c, d), x), ac)), s), b);
  const II = (a, b, c, d, x, s, ac) => AddUnsigned(RotateLeft(AddUnsigned(a, AddUnsigned(AddUnsigned(I(b, c, d), x), ac)), s), b);

  const ConvertToWordArray = (string) => {
    const lMessageLength = string.length;
    const lNumberOfWords_temp1 = lMessageLength + 8;
    const lNumberOfWords_temp2 = (lNumberOfWords_temp1 - (lNumberOfWords_temp1 % 64)) / 64;
    const lNumberOfWords = (lNumberOfWords_temp2 + 1) * 16;
    const lWordArray = Array(lNumberOfWords).fill(0);
    let lByteCount = 0;
    while (lByteCount < lMessageLength) {
      const lWordCount = (lByteCount - (lByteCount % 4)) / 4;
      const lBytePosition = (lByteCount % 4) * 8;
      lWordArray[lWordCount] = lWordArray[lWordCount] | (string.charCodeAt(lByteCount) << lBytePosition);
      lByteCount++;
    }
    const lWordCount = (lByteCount - (lByteCount % 4)) / 4;
    const lBytePosition = (lByteCount % 4) * 8;
    lWordArray[lWordCount] = lWordArray[lWordCount] | (0x80 << lBytePosition);
    lWordArray[lNumberOfWords - 2] = lMessageLength << 3;
    lWordArray[lNumberOfWords - 1] = lMessageLength >>> 29;
    return lWordArray;
  };
  const WordToHex = (lValue) => {
    let WordToHexValue = "";
    for (let lCount = 0; lCount <= 3; lCount++) {
      const lByte = (lValue >>> (lCount * 8)) & 255;
      const WordToHexValue_temp = "0" + lByte.toString(16);
      WordToHexValue = WordToHexValue + WordToHexValue_temp.substring(WordToHexValue_temp.length - 2);
    }
    return WordToHexValue;
  };
  const Utf8Encode = (string) => {
    string = string.replace(/\r\n/g, "\n");
    let utftext = "";
    for (let n = 0; n < string.length; n++) {
      const c = string.charCodeAt(n);
      if (c < 128) {
        utftext += String.fromCharCode(c);
      } else if (c > 127 && c < 2048) {
        utftext += String.fromCharCode((c >> 6) | 192);
        utftext += String.fromCharCode((c & 63) | 128);
      } else {
        utftext += String.fromCharCode((c >> 12) | 224);
        utftext += String.fromCharCode(((c >> 6) & 63) | 128);
        utftext += String.fromCharCode((c & 63) | 128);
      }
    }
    return utftext;
  };

  const x = ConvertToWordArray(Utf8Encode(str));
  let a = 0x67452301;
  let b = 0xEFCDAB89;
  let c = 0x98BADCFE;
  let d = 0x10325476;
  const S11 = 7; const S12 = 12; const S13 = 17; const S14 = 22;
  const S21 = 5; const S22 = 9; const S23 = 14; const S24 = 20;
  const S31 = 4; const S32 = 11; const S33 = 16; const S34 = 23;
  const S41 = 6; const S42 = 10; const S43 = 15; const S44 = 21;

  for (let k = 0; k < x.length; k += 16) {
    const AA = a; const BB = b; const CC = c; const DD = d;
    a = FF(a, b, c, d, x[k + 0], S11, 0xD76AA478); d = FF(d, a, b, c, x[k + 1], S12, 0xE8C7B756); c = FF(c, d, a, b, x[k + 2], S13, 0x242070DB); b = FF(b, c, d, a, x[k + 3], S14, 0xC1BDCEEE);
    a = FF(a, b, c, d, x[k + 4], S11, 0xF57C0FAF); d = FF(d, a, b, c, x[k + 5], S12, 0x4787C62A); c = FF(c, d, a, b, x[k + 6], S13, 0xA8304613); b = FF(b, c, d, a, x[k + 7], S14, 0xFD469501);
    a = FF(a, b, c, d, x[k + 8], S11, 0x698098D8); d = FF(d, a, b, c, x[k + 9], S12, 0x8B44F7AF); c = FF(c, d, a, b, x[k + 10], S13, 0xFFFF5BB1); b = FF(b, c, d, a, x[k + 11], S14, 0x895CD7BE);
    a = FF(a, b, c, d, x[k + 12], S11, 0x6B901122); d = FF(d, a, b, c, x[k + 13], S12, 0xFD987193); c = FF(c, d, a, b, x[k + 14], S13, 0xA679438E); b = FF(b, c, d, a, x[k + 15], S14, 0x49B40821);

    a = GG(a, b, c, d, x[k + 1], S21, 0xF61E2562); d = GG(d, a, b, c, x[k + 6], S22, 0xC040B340); c = GG(c, d, a, b, x[k + 11], S23, 0x265E5A51); b = GG(b, c, d, a, x[k + 0], S24, 0xE9B6C7AA);
    a = GG(a, b, c, d, x[k + 5], S21, 0xD62F105D); d = GG(d, a, b, c, x[k + 10], S22, 0x02441453); c = GG(c, d, a, b, x[k + 15], S23, 0xD8A1E681); b = GG(b, c, d, a, x[k + 4], S24, 0xE7D3FBC8);
    a = GG(a, b, c, d, x[k + 9], S21, 0x21E1CDE6); d = GG(d, a, b, c, x[k + 14], S22, 0xC33707D6); c = GG(c, d, a, b, x[k + 3], S23, 0xF4D50D87); b = GG(b, c, d, a, x[k + 8], S24, 0x455A14ED);
    a = GG(a, b, c, d, x[k + 13], S21, 0xA9E3E905); d = GG(d, a, b, c, x[k + 2], S22, 0xFCEFA3F8); c = GG(c, d, a, b, x[k + 7], S23, 0x676F02D9); b = GG(b, c, d, a, x[k + 12], S24, 0x8D2A4C8A);

    a = HH(a, b, c, d, x[k + 5], S31, 0xFFFA3942); d = HH(d, a, b, c, x[k + 8], S32, 0x8771F681); c = HH(c, d, a, b, x[k + 11], S33, 0x6D9D6122); b = HH(b, c, d, a, x[k + 14], S34, 0xFDE5380C);
    a = HH(a, b, c, d, x[k + 1], S31, 0xA4BEEA44); d = HH(d, a, b, c, x[k + 4], S32, 0x4BDECFA9); c = HH(c, d, a, b, x[k + 7], S33, 0xF6BB4B60); b = HH(b, c, d, a, x[k + 10], S34, 0xBEBFBC70);
    a = HH(a, b, c, d, x[k + 13], S31, 0x289B7EC6); d = HH(d, a, b, c, x[k + 0], S32, 0xEAA127FA); c = HH(c, d, a, b, x[k + 3], S33, 0xD4EF3085); b = HH(b, c, d, a, x[k + 6], S34, 0x04881D05);
    a = HH(a, b, c, d, x[k + 9], S31, 0xD9D4D039); d = HH(d, a, b, c, x[k + 12], S32, 0xE6DB99E5); c = HH(c, d, a, b, x[k + 15], S33, 0x1FA27CF8); b = HH(b, c, d, a, x[k + 2], S34, 0xC4AC5665);

    a = II(a, b, c, d, x[k + 0], S41, 0xF4292244); d = II(d, a, b, c, x[k + 7], S42, 0x432AFF97); c = II(c, d, a, b, x[k + 14], S43, 0xAB9423A7); b = II(b, c, d, a, x[k + 5], S44, 0xFC93A039);
    a = II(a, b, c, d, x[k + 12], S41, 0x655B59C3); d = II(d, a, b, c, x[k + 3], S42, 0x8F0CCC92); c = II(c, d, a, b, x[k + 10], S43, 0xFFEFF47D); b = II(b, c, d, a, x[k + 1], S44, 0x85845DD1);
    a = II(a, b, c, d, x[k + 8], S41, 0x6FA87E4F); d = II(d, a, b, c, x[k + 15], S42, 0xFE2CE6E0); c = II(c, d, a, b, x[k + 6], S43, 0xA3014314); b = II(b, c, d, a, x[k + 13], S44, 0x4E0811A1);
    a = II(a, b, c, d, x[k + 4], S41, 0xF7537E82); d = II(d, a, b, c, x[k + 11], S42, 0xBD3AF235); c = II(c, d, a, b, x[k + 2], S43, 0x2AD7D2BB); b = II(b, c, d, a, x[k + 9], S44, 0xEB86D391);

    a = AddUnsigned(a, AA); b = AddUnsigned(b, BB); c = AddUnsigned(c, CC); d = AddUnsigned(d, DD);
  }
  return (WordToHex(a) + WordToHex(b) + WordToHex(c) + WordToHex(d)).toLowerCase();
}

function getStoreIcon(store, title) {
  if (store && productFallbackIcons[store]) {
    return productFallbackIcons[store];
  }
  const category = getItemCategory(title || "");
  switch (category) {
    case "supplement": return "dumbbell";
    case "electronics": return "cpu";
    case "cosmetics": return "flower";
    case "fashion": return "shirt";
    case "health": return "heart-pulse";
    case "home": return "home";
    case "grocery": return "shopping-cart";
    default: return "package-search";
  }
}

const isMobile = /Android|iPhone|iPad|iPod/i.test(navigator.userAgent);
window.SEARCH_TIMEOUT = 6000;

function optimizeForMobile() {
  if (isMobile) {
    console.log("Mobil Mod: Optimizasyonlar devreye alındı.");
    document.documentElement.style.setProperty('--animation-speed', '0s');
    window.SEARCH_TIMEOUT = 3000;

    const svgWrapper = document.querySelector("#quantumScanOverlay div");
    if (svgWrapper) {
      svgWrapper.querySelectorAll("svg").forEach(svg => {
        svg.style.opacity = "0";
        svg.style.visibility = "hidden";
      });
    }
  }
}

function persistQuantumState() {
  const globalCheckbox = document.getElementById("globalModeCheckbox");
  const data = {
    isGlobalActive: globalCheckbox ? globalCheckbox.checked : false
  };
  localStorage.setItem("almadan_state", JSON.stringify(data));
  console.debug("Durum kaydedildi.", data);
}

async function initializeAlmadanApp() {
  if (window.__almadanAppInitialized) return;
  window.__almadanAppInitialized = true;
  applyTheme();
  optimizeForMobile();
  scheduleAdsense();

  window.__almadanLoadLucide(true);

  bindEvents();
  // app.min.js window "load"'dan SONRA tembel yükleniyor (index.html); bu
  // durumda "load" dinleyicisi hiç tetiklenmiyor ve SW (offline + push)
  // hiç kaydolmuyordu.
  if (document.readyState === "complete") {
    scheduleIdleTask(registerServiceWorker, 2000);
  } else {
    window.addEventListener("load", () => {
      scheduleIdleTask(registerServiceWorker, 2000);
    }, { once: true });
  }
  updateNetworkStatus();
  updateGpsStatusUI();
  const recoverySession = readRecoverySession();
  if (recoverySession) {
    showPasswordReset(recoverySession);
    scheduleIdleTask(loadSession, 80);
  } else if (window.location.hash) {
    // Çerezlerin tarayıcıya işlenmesini bekle -- aksi halde hemen ardından
    // gelen loadSession() henüz eski (çıkış yapılmış) durumu görüp üzerine yazabilir.
    const confirmed = await completeEmailConfirmSession();
    if (!confirmed) scheduleIdleTask(loadSession, 80);
  } else {
    scheduleIdleTask(loadSession, 40);
  }
  checkSharedListUrl();
  const initialRouteView = _PATH_TO_VIEW[window.location.pathname];
  if (initialRouteView && initialRouteView !== "discover") {
    await switchView(initialRouteView, { pushHistory: false });
    if (window.location.pathname === "/fis-tarayici") {
      try { toggleScannerArea("ocr"); } catch {}
    }
  }
  checkInitialSearchQuery();
  scheduleIdleTask(loadLatestCampaigns, 80);
  scheduleIdleTask(loadEditorialPicks, 110);
  scheduleIdleTask(loadProductUrlSuggestions, 150);
}

window.selectHeroCategory = function(category, btnElement) {
  const select = document.getElementById("searchCategorySelector");
  if (select) {
    let opt = Array.from(select.options).find(o => o.value === category);
    if (!opt) {
      opt = document.createElement("option");
      opt.value = category;
      opt.textContent = category;
      select.appendChild(opt);
    }
    select.value = category;
    handleCategoryChange();
  }
  document.querySelectorAll(".hero-cat-pill").forEach(el => {
    el.classList.toggle("active", el === btnElement);
  });
  const input = document.getElementById("productUrl");
  if (input) {
    const placeholders = {
      general: "Ürün adı, barkod numarası veya ürün linki yapıştır… (Örn: iPhone 17, Airfryer, Ayçiçek Yağı)",
      electronics: "Telefon, bilgisayar, kulaklık veya model kodu yaz… (Örn: iPhone 17 256 GB, AirPods Pro 2)",
      grocery: "Market ürünü, gıda veya deterjan adı yaz… (Örn: Yudum Ayçiçek Yağı 5 L, Çaykur 1 Kg)",
      fashion: "Kıyafet, ayakkabı veya kombin parçası ara… (Örn: Bej Trençkot, Beyaz Deri Sneaker, Kaşe Kaban)",
      cosmetics: "Cilt bakımı, güneş kremi veya parfüm ara… (Örn: La Roche Posay SPF50+, Maybelline Maskara)",
      home: "Ev aleti, kahve makinesi veya mutfak ürünü ara… (Örn: Philips Airfryer XXL, Karaca Kahve Makinesi)"
    };
    input.placeholder = placeholders[category] || placeholders.general;
    input.focus();
  }
};

/* ── Merkezi Özellik Bayrakları (audit #108) ─────────────────────────────── */
window.__ALMADAN_FLAGS = {
  whatsapp_notifications: false,
  shipping_badges: false,
  demo_receipt_save: false,
  shopping_guides: true,
  location_selector: true,
  price_voting: true,
  product_alternatives: true,
  ocr_barcode_fallback: true,
  deal_share_card: true,
  personal_inflation: true,
  store_request_board: true,
  card_net_price: true,
  unit_price_default_sort: true,
  price_sparkline: true,
};

function isFeatureEnabled(name) {
  return Boolean(window.__ALMADAN_FLAGS && window.__ALMADAN_FLAGS[name]);
}

function applyFeatureFlags() {
  document.querySelectorAll("[data-feature-flag]").forEach((el) => {
    const key = el.getAttribute("data-feature-flag");
    if (!key) return;
    const enabled = isFeatureEnabled(key);
    el.hidden = !enabled;
    el.classList.toggle("hidden", !enabled);
  });
}

async function loadFeatureFlags() {
  applyFeatureFlags();
  try {
    const res = await fetch("/api/v1/feature-flags", { credentials: "same-origin" });
    if (!res.ok) return;
    const data = await res.json();
    if (data && data.flags && typeof data.flags === "object") {
      window.__ALMADAN_FLAGS = { ...window.__ALMADAN_FLAGS, ...data.flags };
      applyFeatureFlags();
    }
  } catch (e) {
    // Varsayılan güvenli bayraklarla devam et
  }
}

if (document.readyState === "loading") {
  document.addEventListener("DOMContentLoaded", () => {
    loadFeatureFlags();
    initializeAlmadanApp();
  }, { once: true });
} else {
  loadFeatureFlags();
  initializeAlmadanApp();
}

// E-posta onay linkine tıklayınca Supabase #access_token=...&type=signup
// fragmanıyla siteye döner -- bunu yakalayıp otomatik oturum aç, kullanıcı
// ad soyad/telefon gibi bilgileri BAŞTAN girmek zorunda kalmasın.
async function completeEmailConfirmSession() {
  if (!window.location.hash) return false;
  const params = new URLSearchParams(window.location.hash.slice(1));
  const type = params.get("type");
  const accessToken = params.get("access_token");
  if (!accessToken || (type !== "signup" && type !== "email_change" && type !== "magiclink")) return false;

  history.replaceState(null, "", `${window.location.pathname}${window.location.search}`);
  try {
    const result = await api("/auth/session/exchange", {
      method: "POST",
      body: JSON.stringify({
        access_token: accessToken,
        refresh_token: params.get("refresh_token"),
      }),
    });
    state.auth = { enabled: true, authenticated: true, user: result.user };
    renderAccountButton();
    handleCategoryChange();
    await loadProducts();
    await loadCartFromBackend();
    showToast("Hesabın onaylandı, hoş geldin! Bilgilerini tamamlayalım.");
    showAccount();
    return true;
  } catch (error) {
    console.warn("E-posta onayı sonrası otomatik giriş başarısız:", error.message);
    return false;
  }
}

/* ── "Haftanın En Çok Düşenleri" vitrini ──────────────────────────────── */
async function loadLatestCampaigns() {
  const section = document.getElementById("latestCampaignsSection");
  const grid = document.getElementById("latestCampaignsGrid");
  if (!section || !grid) return;
  try {
    const res = await fetch("/api/campaigns/latest?limit=20");
    if (!res.ok) return;
    const data = await res.json();
    const rawCampaigns = data.campaigns || [];
    const seenStores = new Set();
    const campaigns = [];
    for (const c of rawCampaigns) {
      const slug = String(c.store_slug || c.store_name || "").toLowerCase();
      if (slug && seenStores.has(slug)) continue;
      if (slug) seenStores.add(slug);
      campaigns.push(c);
      if (campaigns.length >= 8) break;
    }
    if (!campaigns.length) return;

    grid.innerHTML = campaigns
      .map((c) => {
        const storeName = escapeHtml(c.store_name || c.store_slug || "Mağaza");
        const title = escapeHtml(c.title || "Yeni Kampanya");
        const desc = escapeHtml((c.description || "").slice(0, 95));
        const url = c.catalog_url ? escapeHtml(addAffiliateTag(c.catalog_url, c.store_slug)) : "";
        const brand = getStoreBrand(c.store_slug);
        return `
          <a href="${url || "#"}" target="_blank" rel="nofollow noopener noreferrer" class="campaign-vitrin-card">
            <div style="display:flex;align-items:center;justify-content:space-between;gap:8px;">
              <div style="display:flex;align-items:center;gap:9px;">
                <div style="width:32px;height:32px;border-radius:9px;background:${brand.bg};color:${brand.color};display:flex;align-items:center;justify-content:center;font-size:13px;font-weight:800;flex-shrink:0;box-shadow:0 2px 6px rgba(0,0,0,0.08);">${storeName.charAt(0).toUpperCase()}</div>
                <span style="font-size:13px;font-weight:800;color:var(--ink);">${storeName}</span>
              </div>
              <span style="font-size:10px;font-weight:800;color:var(--green-ink);background:var(--green-bg);padding:3px 8px;border-radius:999px;">AKTİF</span>
            </div>
            <div style="font-size:13.5px;font-weight:800;color:var(--ink);line-height:1.35;">🔥 ${title}</div>
            ${desc ? `<div style="font-size:12px;color:var(--ink-2);line-height:1.45;">${desc}</div>` : ""}
            <div style="margin-top:auto;padding-top:4px;font-size:11.5px;font-weight:700;color:var(--green-ink);display:flex;align-items:center;gap:4px;">
              Kampanyayı İncele <span>→</span>
            </div>
          </a>`;
      })
      .join("");
    section.classList.remove("hidden");
  } catch (e) {
    // Sessizce geç — ana sayfa deneyimini bozmasın
  }
}

/* ── "Almadan Seçti" editoryal öne çıkanlar ────────────────────────────── */
async function loadEditorialPicks() {
  const section = document.getElementById("editorialPicksSection");
  const grid = document.getElementById("editorialPicksGrid");
  if (!section || !grid) return;
  try {
    const res = await fetch("/api/editorial-picks?limit=8");
    if (!res.ok) return;
    const data = await res.json();
    const picks = data.picks || [];
    if (!picks.length) return;

    grid.innerHTML = picks
      .map((p) => {
        const title = escapeHtml(p.title || "Ürün");
        const note = escapeHtml((p.note || "").slice(0, 95));
        const priceStr = p.price ? currency.format(Number(p.price)) : "";
        const url = p.url ? escapeHtml(p.url) : "#";
        const searchQuery = p.search_query || p.title || "";
        const brand = getStoreBrand(p.source);
        return `
          <a href="${url}" ${p.search_query ? `onclick="event.preventDefault(); triggerSuggestionSearch(${inlineJsArg(searchQuery)});"` : `target="_blank" rel="sponsored nofollow noopener noreferrer"`}
             class="editorial-pick-card">
            <div style="display:flex;align-items:center;justify-content:space-between;gap:8px;">
              <div style="display:flex;align-items:center;gap:8px;">
                <div style="width:28px;height:28px;border-radius:8px;background:${brand.bg};color:${brand.color};display:flex;align-items:center;justify-content:center;font-size:12px;font-weight:800;flex-shrink:0;">${(p.source || "?").charAt(0).toUpperCase()}</div>
                <span style="font-size:12px;font-weight:700;color:var(--ink-2);">${escapeHtml(brand.name || storeDisplayName(p.source) || "")}</span>
              </div>
              <span class="picked-badge">⭐ SEÇKİ</span>
            </div>
            <div style="font-size:13.5px;font-weight:800;color:var(--ink);line-height:1.35;">${title}</div>
            ${priceStr ? `<div style="font-size:16px;font-weight:800;color:var(--green-ink);">${priceStr} <span style="font-size:11px;font-weight:600;color:var(--ink-2);">başlayan</span></div>` : ""}
            ${note ? `<div style="font-size:11.5px;color:var(--ink-2);line-height:1.4;">${note}</div>` : ""}
            <div style="margin-top:auto;padding-top:4px;font-size:11.5px;font-weight:800;color:var(--green-ink);display:flex;align-items:center;gap:4px;">
              Mağazaları Kıyasla <span>→</span>
            </div>
          </a>`;
      })
      .join("");
    section.classList.remove("hidden");
  } catch (e) {
    // Sessizce geç -- ana sayfa deneyimini bozmasın
  }
}

/* ── Ürün linki kutusu için gerçek arama geçmişinden autocomplete ─────── */
async function loadProductUrlSuggestions() {
  const datalist = document.getElementById("productUrlHistory");
  if (!datalist) return;
  try {
    const res = await fetch("/api/search-suggestions?limit=10");
    if (!res.ok) return;
    const data = await res.json();
    const suggestions = data.suggestions || [];
    datalist.innerHTML = suggestions.map(s => `<option value="${escapeHtml(s)}"></option>`).join("");
  } catch (e) {
    // Sessizce geç
  }
}

function bindAppViewEvents() {
  const once = (id, ev, fn) => {
    const el = document.getElementById(id);
    if (!el || el.dataset[`bound_${ev}`]) return;
    el.dataset[`bound_${ev}`] = "1";
    el.addEventListener(ev, fn);
  };
  const onboardingModal = document.getElementById("onboardingModal");
  if (onboardingModal && !onboardingModal.dataset.bound_modal) {
    onboardingModal.dataset.bound_modal = "1";
    onboardingModal.addEventListener("close", () => localStorage.setItem(_ONBOARDING_KEY, "1"));
    onboardingModal.addEventListener("click", (e) => {
      if (e.target === onboardingModal) closeOnboarding();
    });
  }
  once("quickCartAddBtn", "click", addQuickCartItem);
  once("quickCartInput", "keypress", (e) => { if (e.key === "Enter") addQuickCartItem(); });
  once("clearCartBtn", "click", clearCart);
  once("shareListBtn", "click", shareCartList);
  once("simulateBarcodeBtn", "click", () => toggleScannerArea("barcode"));
  once("simulateOcrBtn", "click", () => toggleScannerArea("ocr"));
  once("runBarcodeScanBtn", "click", runBarcodeScan);
  once("barcodeSelector", "keydown", (e) => { if (e.key === "Enter") { e.preventDefault(); runBarcodeScan(); } });
  once("stopBarcodeScanBtn", "click", stopLiveBarcodeScanner);
  once("runOcrScanBtn", "click", runOcrScan);
  once("barcodeImageInput", "change", scanBarcodeImage);
  once("receiptImageInput", "change", previewReceiptFile);
  once("receiptGalleryInput", "change", previewReceiptFile);
  once("receiptMonthFilter", "change", (event) => loadReceipts(event.target.value));
  once("optModeSingle", "click", () => switchOptimizerMode("single"));
  once("optModeSplit", "click", () => switchOptimizerMode("split"));
  initTrLocationPicker();
  if (typeof updateAccountSyncBanners === "function") updateAccountSyncBanners();
  if (window.lucide) lucide.createIcons();
}

let _appViewsMountPromise = null;
async function ensureAppViewsMounted() {
  if (document.getElementById("trackingView") && document.getElementById("cartView")) {
    bindAppViewEvents();
    return true;
  }
  if (_appViewsMountPromise) return _appViewsMountPromise;
  _appViewsMountPromise = (async () => {
    try {
      const mount = document.getElementById("appRouteMount");
      if (!mount) return false;
      const res = await fetch("/static/app-views.html", { cache: "force-cache" });
      if (!res.ok) return false;
      mount.innerHTML = await res.text();
      bindAppViewEvents();
      return true;
    } catch {
      return false;
    }
  })();
  return _appViewsMountPromise;
}

const _VIEW_TO_PATH = {
  discover: "/",
  tracking: "/radar",
  cart: "/sepet",
  savings: "/tasarrufum",
  bulletins: "/bultenler",
};
const _PATH_TO_VIEW = {
  "/": "discover",
  "/ara": "discover",
  "/radar": "tracking",
  "/sepet": "cart",
  "/fis-tarayici": "cart",
  "/tasarrufum": "savings",
  "/bultenler": "bulletins",
};

function bindEvents() {
  document.querySelectorAll("[data-view]").forEach((button) => {
    button.addEventListener("click", (e) => {
      if (e.metaKey || e.ctrlKey || e.shiftKey) return;
      e.preventDefault();
      switchView(button.dataset.view);
    });
  });

  window.addEventListener("popstate", () => {
    const v = _PATH_TO_VIEW[window.location.pathname] || "discover";
    switchView(v, { pushHistory: false });
  });

  document.getElementById("urlForm")?.addEventListener("submit", parseProduct);
  document.getElementById("pasteButton")?.addEventListener("click", pasteUrl);
  document.getElementById("refreshButton")?.addEventListener("click", refreshAllPrices);
  document.getElementById("dialogClose")?.addEventListener("click", closeDialog);
  document.getElementById("notificationButton")?.addEventListener("click", showNotifications);
  document.getElementById("accountButton")?.addEventListener("click", showAccount);

  const globalCheckbox = document.getElementById("globalModeCheckbox");
  if (globalCheckbox) {
    globalCheckbox.addEventListener("change", persistQuantumState);
  }

  document.getElementById("themeToggleButton")?.addEventListener("click", toggleTheme);
  document.getElementById("micButton")?.addEventListener("click", startVoiceSearch);
  bindAppViewEvents();

  window.addEventListener("online", () => {
    updateNetworkStatus();
    flushPendingSharedSync();
  });
  window.addEventListener("offline", updateNetworkStatus);

  document.getElementById("productDialog")?.addEventListener("click", (event) => {
    if (event.target.id === "productDialog") closeDialog();
  });

  // Category Selector change listener
  const categorySelector = document.getElementById("searchCategorySelector");
  if (categorySelector) {
    categorySelector.addEventListener("change", handleCategoryChange);
  }
}

function requestHeaders(extra = {}, method = "GET") {
  const csrfToken = document.cookie
    .split("; ")
    .find((row) => row.startsWith("csrf_token="))
    ?.split("=")
    .slice(1)
    .join("=");
  return {
    "Content-Type": "application/json",
    "X-Device-ID": state.deviceId,
    ...(["POST", "PUT", "PATCH", "DELETE"].includes(String(method).toUpperCase()) && csrfToken
      ? { "X-CSRF-Token": decodeURIComponent(csrfToken) }
      : {}),
    ...extra,
  };
}

async function api(path, options = {}) {
  const method = String(options.method || "GET").toUpperCase();
  const { timeoutMs, _csrfRetried, ...fetchOptions } = options;
  // timeoutMs: sunucu takılırsa yükleme ekranı sonsuza dek açık kalmasın.
  let timer = null;
  if (timeoutMs && !fetchOptions.signal) {
    const controller = new AbortController();
    fetchOptions.signal = controller.signal;
    timer = setTimeout(() => controller.abort(), timeoutMs);
  }
  let response;
  try {
    response = await fetch(path, {
      ...fetchOptions,
      credentials: "same-origin",
      headers: requestHeaders(fetchOptions.headers || {}, method),
    });
  } catch (error) {
    if (error?.name === "AbortError" && timer) {
      const err = new Error("Sunucu zamanında yanıt vermedi.");
      err.timeout = true;
      throw err;
    }
    const err = new Error(navigator.onLine === false ? "İnternet bağlantın yok gibi görünüyor." : "Sunucuya ulaşılamadı.");
    err.network = true;
    throw err;
  } finally {
    if (timer) clearTimeout(timer);
  }

  const contentType = response.headers.get("content-type") || "";
  const data = contentType.includes("application/json")
    ? await response.json()
    : { detail: await response.text() || `Sunucu hatası (${response.status})` };

  // CSRF çerezi/token'ı 2 saatte doluyor: sekme uzun açık kaldıysa ilk POST
  // 403 alıyor ve sunucu bayat çerezi siliyor. Yeni çerezi almak için ucuz bir
  // GET yapıp isteği BİR KEZ tekrarla (kullanıcının ilk işlemi sessizce
  // kaybolmasın). Body'si akış (FormData/Blob değil) olmayan isteklerde güvenli.
  if (response.status === 403 && !options._csrfRetried
      && /CSRF/i.test(String(data?.detail || ""))
      && ["POST", "PUT", "PATCH", "DELETE"].includes(method)) {
    try { await fetch("/health", { credentials: "same-origin", cache: "no-store" }); } catch (_) {}
    return api(path, { ...options, _csrfRetried: true });
  }

  if (!response.ok) {
    const err = new Error(apiErrorMessage(data, response.status));
    err.status = response.status;
    throw err;
  }
  return data;
}

// Bir API çağrısı "giriş gerekli" (401/403 + yetki mesajı) ile başarısız
// olduğunda true döner -- takip/bildirim gibi hesap gerektiren işlemler
// için ortak kontrol.
function isLoginRequiredError(error) {
  return error && (error.status === 401 || error.status === 403);
}

// ── Onboarding ─────────────────────────────────────────────────────────────
let _onboardingStep = 0;
const _ONBOARDING_KEY = "almadan_onboarded_v1";

function showOnboarding() {
  if (localStorage.getItem(_ONBOARDING_KEY)) return;
  // Uygulama tembel yüklendiği için (ilk tıklamada) loadSession() -> 800ms
  // sonra bu fonksiyon tetikleniyor. Kullanıcının ilk tıklaması genelde
  // "Fiyatları Karşılaştır" oluyor -- tam o an onboarding'i acarsak
  // kullanıcının kendi başlattığı işlemin üstüne biniyor (canlı UX testinde
  // bulundu). Bir işlem/pencere zaten sürüyorsa hiç açma; sonraki idle anda
  // (dialog kapandığında) tekrar denenmeyecek olsa da rahatsız etmemiş oluruz.
  const busy = document.getElementById("quantumScanOverlay")?.style.display === "flex"
    || document.getElementById("productDialog")?.open
    || document.getElementById("sellerSelectionDialog")?.open;
  if (busy) return;
  const modal = document.getElementById("onboardingModal");
  if (!modal) return;
  if (!modal.open) modal.showModal();
  lucide.createIcons();
}

function closeOnboarding() {
  const modal = document.getElementById("onboardingModal");
  if (modal && modal.open) modal.close();
  localStorage.setItem(_ONBOARDING_KEY, "1");
}

function goOnboardingStep(step) {
  const steps = document.querySelectorAll(".onboarding-step");
  const dots = document.querySelectorAll(".onboarding-dot");
  const prevBtn = document.getElementById("onboardingPrev");
  const nextBtn = document.getElementById("onboardingNext");
  if (!steps.length) return;

  steps.forEach((s) => (s.style.display = "none"));
  dots.forEach((d) => (d.style.background = "var(--line, #ddd)"));

  const target = steps[step];
  if (target) target.style.display = "block";
  const dot = dots[step];
  if (dot) dot.style.background = "#287a50";

  _onboardingStep = step;
  if (prevBtn) prevBtn.disabled = step === 0;
  if (nextBtn) {
    if (step === steps.length - 1) {
      nextBtn.textContent = "Başlayalım!";
      nextBtn.onclick = closeOnboarding;
    } else {
      nextBtn.textContent = "İleri →";
      nextBtn.onclick = () => onboardingNav(1);
    }
  }
}

function onboardingNav(dir) {
  const steps = document.querySelectorAll(".onboarding-step");
  const next = Math.max(0, Math.min(steps.length - 1, _onboardingStep + dir));
  goOnboardingStep(next);
}
// ───────────────────────────────────────────────────────────────────────────

async function loadSession() {
  try {
    state.auth = await api("/auth/session");
  } catch {
    state.auth = { enabled: false, authenticated: false, user: null };
  }
  renderAccountButton();
  handleCategoryChange();
  loadProducts();
  if (state.auth.authenticated) {
    scheduleIdleTask(loadCartFromBackend, 400);
    scheduleIdleTask(maybePromptPhoneVerification, 1200);
  }
  if (new URLSearchParams(window.location.search).get("onboarding") === "1") {
    setTimeout(showOnboarding, 400);
  }
}

// Fake kullanıcıları engellemek için: telefonu doğrulanmamış hesaplara,
// oturum başına en fazla bir kez, doğrulama dialogu göster.
function maybePromptPhoneVerification() {
  const user = state.auth?.user;
  if (!user || !user.phone || user.phone_verified) return;
  // Sunucuda SMS servisi yoksa pencere hata vermekten baska ise yaramaz.
  if (state.auth?.sms_available === false) return;
  if (sessionStorage.getItem("almadan_phone_verify_dismissed") === user.phone) return;
  promptPhoneVerification(user.phone);
}

function promptPhoneVerification(phone, codeSent = false) {
  const dialog = document.getElementById("productDialog");
  const content = document.getElementById("dialogContent");
  if (!dialog || !content) return;

  content.innerHTML = `
    <div class="dialog-body auth-dialog">
      <p class="eyebrow">TELEFON DOĞRULAMA</p>
      <h2>Telefon numaranı doğrula.</h2>
      <p class="auth-copy" style="margin-bottom: 16px; font-size: 13px; color: var(--ink-light);">
        Hesabının gerçek olduğundan emin olmak için <b>${escapeHtml(phone)}</b> numarasına gönderdiğimiz kodu gir.
      </p>
      <div id="phoneVerifyError" class="auth-error" hidden></div>
      ${codeSent ? `
        <div class="manual-fields">
          <label class="manual-field">
            <span>Doğrulama Kodu</span>
            <input id="phoneVerifyCode" type="text" inputmode="numeric" maxlength="6" placeholder="6 haneli kod" style="width: 100%; min-height: 44px; padding: 0 12px; border: 1px solid var(--line); border-radius: 6px; font-family: inherit; font-size: 14px;">
          </label>
        </div>
        <div class="dialog-actions" style="margin-top: 20px;">
          <button class="secondary-button" type="button" onclick="dismissPhoneVerification('${phone}')">Daha Sonra</button>
          <button class="primary-button" type="button" onclick="confirmPhoneVerification('${phone}')">Doğrula</button>
        </div>
      ` : `
        <div class="dialog-actions" style="margin-top: 20px;">
          <button class="secondary-button" type="button" onclick="dismissPhoneVerification('${phone}')">Daha Sonra</button>
          <button class="primary-button" type="button" onclick="sendPhoneVerificationCode('${phone}')">Kod Gönder</button>
        </div>
      `}
    </div>
  `;
  dialog.showModal();
}

function dismissPhoneVerification(phone) {
  sessionStorage.setItem("almadan_phone_verify_dismissed", phone);
  closeDialog();
}

async function sendPhoneVerificationCode(phone) {
  try {
    await api("/auth/otp/send", { method: "POST", body: JSON.stringify({ phone }) });
    showToast("Doğrulama kodu gönderildi.");
    promptPhoneVerification(phone, true);
  } catch (error) {
    showToast(error.message);
  }
}

async function confirmPhoneVerification(phone) {
  const code = document.getElementById("phoneVerifyCode")?.value.trim();
  if (!code || code.length !== 6) {
    showToast("6 haneli kodu gir.");
    return;
  }
  try {
    const result = await api("/auth/otp/verify", {
      method: "POST",
      body: JSON.stringify({ phone, code }),
    });
    state.auth.user = { ...state.auth.user, ...result.user, phone_verified: true };
    sessionStorage.removeItem("almadan_phone_verify_dismissed");
    closeDialog();
    showToast("Telefon doğrulandı!");
  } catch (error) {
    showToast(error.message);
  }
}

function updateAccountSyncBanners() {
  const authed = Boolean(state.auth && state.auth.authenticated);
  const email = state.auth?.user?.email || "";
  document.querySelectorAll("[data-sync-banner]").forEach((el) => {
    if (authed) {
      el.innerHTML = `<span><strong>Bulut Eşitleme Açık</strong> (${escapeHtml(email || "Hesabın")}): Takip, sepet ve fiş verilerin tüm cihazlarında eşitleniyor.</span>`;
    } else {
      el.innerHTML = `<span><strong>Misafir Modu:</strong> Verilerin yalnızca bu cihazda tutulur. Bulutta eşitlemek ve e-posta bildirimi almak için giriş yap.</span><button type="button" class="text-button" onclick="showAccount()">Giriş Yap</button>`;
    }
  });
}

function renderAccountButton() {
  const label = document.getElementById("accountButtonLabel");
  const button = document.getElementById("accountButton");
  if (!label || !button) return;

  if (state.auth.authenticated) {
    label.textContent = state.auth.user?.email?.split("@")[0] || "Hesabım";
    button.title = state.auth.user?.email || "Hesabım";
  } else {
    label.textContent = "Giriş";
    button.title = "Giriş yap veya hesap oluştur";
  }
  updateAccountSyncBanners();
}

window.openAccountDialog = () => showAccount();

/* ── Keşfet Modüler Sekme Geçişi (audit #49) ─────────────────────────────── */
window.switchDiscoverTab = function(tab, btn) {
  document.querySelectorAll("#discoverModuleTabs .discover-mod-tab[data-discover-tab]").forEach((b) => {
    const on = b === btn || b.getAttribute("data-discover-tab") === tab;
    b.classList.toggle("active", on);
    b.setAttribute("aria-selected", on ? "true" : "false");
  });
  const strip = document.querySelector("#discoverView .feature-strip-grid");
  const camps = document.getElementById("latestCampaignsSection");
  const picks = document.getElementById("editorialPicksSection");
  const radarHeading = document.getElementById("dealGrid")?.previousElementSibling;
  const dealGrid = document.getElementById("dealGrid");
  const recs = document.getElementById("recommendationsSection");
  const recent = document.getElementById("recentlyViewedSection");

  const setShow = (el, visible) => {
    if (!el) return;
    el.style.display = visible ? "" : "none";
  };
  if (tab === "all") {
    [strip, camps, picks, radarHeading, dealGrid, recs, recent].forEach(el => setShow(el, true));
  } else if (tab === "radar") {
    setShow(strip, false); setShow(camps, false); setShow(picks, false);
    setShow(radarHeading, true); setShow(dealGrid, true);
    setShow(recs, false); setShow(recent, false);
  } else if (tab === "campaigns") {
    setShow(strip, false); setShow(camps, true); setShow(picks, true);
    setShow(radarHeading, false); setShow(dealGrid, false);
    setShow(recs, false); setShow(recent, false);
  } else if (tab === "history") {
    setShow(strip, false); setShow(camps, false); setShow(picks, false);
    setShow(radarHeading, false); setShow(dealGrid, false);
    setShow(recs, true); setShow(recent, true);
  }
  // İçeriği olmayan sekme boş ekran göstermesin (yeni kullanıcıda "Geçmiş"
  // bölümleri henüz gizli; kampanya yoksa "Aktif Kampanyalar" da boş).
  const empty = document.getElementById("discoverTabEmpty");
  if (empty) {
    const shown = [strip, camps, picks, dealGrid, recs, recent].some((el) => el && el.offsetHeight > 0);
    const messages = {
      history: "Henüz geçmişin yok. Bir ürün arayıp incelediğinde son baktıkların ve sana özel öneriler burada görünür.",
      campaigns: "Şu an listelenecek aktif kampanya yok. Mağaza kampanyaları güncellendikçe burada görünür.",
      radar: "Fiyat radarın boş. Bir ürünü takibe aldığında fiyat değişimleri burada görünür.",
    };
    empty.textContent = messages[tab] || "";
    empty.hidden = shown || !messages[tab];
  }
};

let activeAuthMethod = "email"; // "email" or "sms"
let authFormMode = "login"; // "login" or "signup" -- sadece "email" sekmesi için
let smsCodeSent = false;

function switchAuthFormMode(mode) {
  authFormMode = mode;
  const content = document.getElementById("dialogContent");
  if (content) renderUnauthenticatedAuth(content);
}

function renderUnauthenticatedAuth(content) {
  if (activeAuthMethod === "email") {
    const isSignup = authFormMode === "signup";
    content.innerHTML = `
      <div class="dialog-body auth-dialog">
        <p class="eyebrow">ALMADAN HESABI</p>
        <h2>${isSignup ? "Hesap oluştur." : "Takiplerini kaybetme."}</h2>

        <div class="auth-tabs" style="display: flex; gap: 16px; margin-bottom: 20px; border-bottom: 1px solid var(--line); padding-bottom: 10px; width: 100%;">
          <button type="button" onclick="switchAuthMethod('email')" style="background: none; border: none; font-weight: bold; cursor: pointer; color: var(--green-dark); border-bottom: 2px solid var(--green-dark); padding-bottom: 8px; font-family: inherit; font-size: 14px;">E-posta ile Giriş</button>
          <button type="button" onclick="switchAuthMethod('sms')" style="background: none; border: none; cursor: pointer; color: var(--ink-light); padding-bottom: 8px; font-family: inherit; font-size: 14px;">SMS ile Giriş</button>
        </div>

        <p class="auth-copy" style="margin-bottom: 16px; font-size: 13px; color: var(--ink-light);">
          ${isSignup ? "Sadece e-posta ve şifre yeterli — telefon, ad soyad gibi bilgileri girdikten sonra tamamlarsın." : "E-posta ile giriş yap. Bu cihazdaki ürünlerin hesabına otomatik taşınsın."}
        </p>

        <div class="manual-fields">
          <label class="manual-field">
            <span>E-posta</span>
            <input id="authEmail" type="email" autocomplete="email" placeholder="ornek@email.com" required>
          </label>
          <label class="manual-field">
            <span>Şifre</span>
            <input id="authPassword" type="password" autocomplete="${isSignup ? "new-password" : "current-password"}" minlength="8" placeholder="En az 8 karakter">
          </label>
          ${isSignup ? `
            <label class="manual-field">
              <span>Şifre (Tekrar)</span>
              <input id="authPasswordConfirm" type="password" autocomplete="new-password" minlength="8" placeholder="Şifreni tekrar yaz">
            </label>
          ` : ""}
        </div>
        ${isSignup ? "" : `
          <button class="auth-link-button" type="button" onclick="showForgotPassword()">
            Şifremi unuttum
          </button>
        `}
        <p class="dialog-error" id="authError" hidden></p>
        <p class="dialog-success" id="authSuccess" hidden></p>
        ${state.auth.enabled ? `
          <div class="dialog-actions">
            <button class="primary-button" type="button" onclick="submitAuth('${isSignup ? "signup" : "login"}')" style="width: 100%;">
              <i data-lucide="${isSignup ? "user-plus" : "log-in"}"></i>
              ${isSignup ? "Hesap oluştur" : "Giriş yap"}
            </button>
          </div>
          <p class="auth-copy" style="margin-top: 14px; font-size: 13px; text-align: center;">
            ${isSignup ? "Zaten hesabın var mı?" : "Hesabın yok mu?"}
            <button class="auth-link-button" type="button" onclick="switchAuthFormMode('${isSignup ? "login" : "signup"}')" style="font-weight: 700;">
              ${isSignup ? "Giriş yap" : "Üye ol"}
            </button>
          </p>
        ` : `
          <p class="dialog-error">Hesap sistemi henüz sunucuda etkinleştirilmedi.</p>
        `}
      </div>
    `;
  } else {
    content.innerHTML = `
      <div class="dialog-body auth-dialog">
        <p class="eyebrow">ALMADAN HESABI</p>
        <h2>SMS ile Hızlı Giriş.</h2>

        <div class="auth-tabs" style="display: flex; gap: 16px; margin-bottom: 20px; border-bottom: 1px solid var(--line); padding-bottom: 10px; width: 100%;">
          <button type="button" onclick="switchAuthMethod('email')" style="background: none; border: none; cursor: pointer; color: var(--ink-light); padding-bottom: 8px; font-family: inherit; font-size: 14px;">E-posta ile Giriş</button>
          <button type="button" onclick="switchAuthMethod('sms')" style="background: none; border: none; font-weight: bold; cursor: pointer; color: var(--green-dark); border-bottom: 2px solid var(--green-dark); padding-bottom: 8px; font-family: inherit; font-size: 14px;">SMS ile Giriş</button>
        </div>

        <p class="auth-copy" style="margin-bottom: 16px; font-size: 13px; color: var(--ink-light);">Şifresiz giriş yap. Telefonuna gelecek tek kullanımlık SMS koduyla hesabına anında ulaş.</p>

        <div class="manual-fields">
          <label class="manual-field">
            <span>Telefon Numarası</span>
            <input id="authSmsPhone" type="tel" placeholder="05XXXXXXXXX" ${smsCodeSent ? 'disabled' : ''}>
          </label>
          ${smsCodeSent ? `
            <label class="manual-field">
              <span>6 Haneli Doğrulama Kodu</span>
              <input id="authSmsCode" type="text" pattern="[0-9]*" inputmode="numeric" maxlength="6" placeholder="******">
            </label>
          ` : ''}
        </div>

        <p class="dialog-error" id="authError" hidden></p>
        <p class="dialog-success" id="authSuccess" hidden></p>

        ${state.auth.enabled ? `
          <div class="dialog-actions" style="margin-top: 20px;">
            ${smsCodeSent ? `
              <button class="secondary-button" type="button" onclick="resetSmsFlow()">Telefonu Değiştir</button>
              <button class="primary-button" type="button" onclick="verifySmsCode()">
                <i data-lucide="check"></i>
                Doğrula ve Giriş Yap
              </button>
            ` : `
              <button class="primary-button" type="button" onclick="sendSmsCode()" style="width: 100%;">
                <i data-lucide="send"></i>
                Kod Gönder
              </button>
            `}
          </div>
        ` : `
          <p class="dialog-error">Hesap sistemi henüz sunucuda etkinleştirilmedi.</p>
        `}
      </div>
    `;
  }
  lucide.createIcons();
  if (typeof togglePhoneField === "function" && activeAuthMethod === "email") togglePhoneField();
}

function switchAuthMethod(method) {
  activeAuthMethod = method;
  const content = document.getElementById("dialogContent");
  if (content) {
    renderUnauthenticatedAuth(content);
  }
}

function resetSmsFlow() {
  smsCodeSent = false;
  const content = document.getElementById("dialogContent");
  if (content) {
    renderUnauthenticatedAuth(content);
  }
}

function normalizePhoneNumber(raw) {
  const digits = raw.replace(/\D/g, "");
  if (digits.startsWith("90") && digits.length === 12) return "+" + digits;
  if (digits.startsWith("0") && digits.length === 11) return "+9" + digits;
  if (digits.length === 10) return "+90" + digits;
  return "+" + digits;
}

async function sendSmsCode() {
  const rawPhone = document.getElementById("authSmsPhone")?.value.trim();
  if (!rawPhone || rawPhone.replace(/\D/g, "").length < 10) {
    showAuthError("Geçerli bir telefon numarası gir.");
    return;
  }
  const phone = normalizePhoneNumber(rawPhone);

  try {
    const errorBox = document.getElementById("authError");
    if (errorBox) errorBox.hidden = true;

    await api("/auth/otp/send", {
      method: "POST",
      body: JSON.stringify({ phone }),
    });

    smsCodeSent = true;
    const content = document.getElementById("dialogContent");
    if (content) {
      renderUnauthenticatedAuth(content);
    }
    showToast("Doğrulama kodu gönderildi.");
  } catch (error) {
    showAuthError(error.message);
  }
}

async function verifySmsCode() {
  const rawPhone = document.getElementById("authSmsPhone")?.value.trim();
  const code = document.getElementById("authSmsCode")?.value.trim();

  if (!rawPhone || !code || code.length !== 6) {
    showAuthError("6 haneli doğrulama kodunu gir.");
    return;
  }
  const phone = normalizePhoneNumber(rawPhone);

  try {
    const errorBox = document.getElementById("authError");
    if (errorBox) errorBox.hidden = true;

    const result = await api("/auth/otp/verify", {
      method: "POST",
      body: JSON.stringify({ phone, code }),
    });

    state.auth = {
      enabled: true,
      authenticated: true,
      user: result.user,
    };
    renderAccountButton();
    handleCategoryChange();
    closeDialog();
    await loadProducts();
    await loadCartFromBackend();
    showToast("Giriş yapıldı.");
  } catch (error) {
    showAuthError(error.message);
  }
}

function promptLoginForTracking(reason) {
  showToast(reason || "Ürün takibi için hesap açman gerekiyor.");
  showAccount();
}

function showAccount() {
  const dialog = document.getElementById("productDialog");
  const content = document.getElementById("dialogContent");

  if (state.auth.authenticated) {
    content.innerHTML = `
      <div class="dialog-body auth-dialog">
        <p class="eyebrow">HESABIN</p>
        <h2>Takiplerin seninle gelsin.</h2>
        <div class="account-summary">
          <span class="account-avatar"><i data-lucide="user-round"></i></span>
          <div>
            <strong>${escapeHtml(state.auth.user?.email || state.auth.user?.phone || "Almadan kullanıcısı")}</strong>
            <p>Takiplerin bu hesapla farklı cihazlarda eşitlenir.</p>
          </div>
        </div>
        <div class="manual-fields">
          <label class="manual-field">
            <span>Ad Soyad</span>
            <input id="profileFullName" type="text" autocomplete="name" maxlength="120" value="${escapeHtml(state.auth.user?.full_name || "")}" placeholder="Ad Soyad">
          </label>
          <label class="manual-field">
            <span>Cinsiyet</span>
            <select id="profileGender">
              <option value="belirtilmemiş">Belirtilmemiş</option>
              <option value="erkek" ${state.auth.user?.gender === "erkek" ? "selected" : ""}>Erkek</option>
              <option value="kadın" ${state.auth.user?.gender === "kadın" ? "selected" : ""}>Kadın</option>
            </select>
          </label>
          <label class="manual-field">
            <span>Bildirim Tercihi</span>
            <select id="profileNotificationPref" onchange="toggleProfilePhoneField()">
              <option value="both" ${state.auth.user?.notification_pref === "both" ? "selected" : ""}>Hem SMS hem E-posta</option>
              <option value="email" ${state.auth.user?.notification_pref === "email" ? "selected" : ""}>Sadece E-posta</option>
              <option value="sms" ${state.auth.user?.notification_pref === "sms" ? "selected" : ""}>Sadece SMS</option>
            </select>
          </label>
          <label class="manual-field" id="profilePhoneField">
            <span>Telefon Numarası</span>
            <div style="display: flex; gap: 8px; align-items: center;">
              <input id="profilePhone" type="tel" value="${escapeHtml(state.auth.user?.phone || "")}" placeholder="05XXXXXXXXX" style="flex: 1;">
              ${state.auth.user?.phone ? (
                state.auth.user?.phone_verified
                  ? `<span style="font-size: 12px; color: var(--green-dark); font-weight: 700; white-space: nowrap;">✓ Doğrulandı</span>`
                  : `<button class="secondary-button" type="button" style="white-space: nowrap; padding: 0 12px; min-height: 40px;" onclick="promptPhoneVerification(state.auth.user.phone)">Doğrula</button>`
              ) : ""}
            </div>
          </label>
          <label class="profile-checkbox">
            <input id="profileSilenceEnabled" type="checkbox" ${state.auth.user?.silence_hours ? "checked" : ""}>
            <span>22:00-08:00 arasında bildirimleri sabaha ertele</span>
          </label>
        </div>
        <p class="dialog-error" id="authError" hidden></p>
        <button class="primary-button auth-submit-button" type="button" onclick="saveProfileSettings()">
          <i data-lucide="save"></i>
          Ayarları kaydet
        </button>
        <button class="danger-button" type="button" onclick="logoutAccount()">
          <i data-lucide="log-out"></i>
          Çıkış yap
        </button>
      </div>
    `;
  } else {
    smsCodeSent = false;
    renderUnauthenticatedAuth(content);
  }

  dialog.showModal();
  lucide.createIcons();
  if (typeof togglePhoneField === "function" && activeAuthMethod === "email") togglePhoneField();
  if (typeof toggleProfilePhoneField === "function") toggleProfilePhoneField();
}

function toggleProfilePhoneField() {
  const pref = document.getElementById("profileNotificationPref")?.value;
  const phoneField = document.getElementById("profilePhoneField");
  if (phoneField) phoneField.hidden = pref === "email";
}

async function saveProfileSettings() {
  const fullName = document.getElementById("profileFullName")?.value.trim() || "";
  const gender = document.getElementById("profileGender")?.value || "belirtilmemiş";
  const notificationPref = document.getElementById("profileNotificationPref")?.value || "both";
  const rawPhone = document.getElementById("profilePhone")?.value.trim() || "";
  const phone = rawPhone ? normalizePhoneNumber(rawPhone) : "";
  const silenceEnabled = Boolean(document.getElementById("profileSilenceEnabled")?.checked);

  if (notificationPref !== "email" && !phone) {
    showAuthError("SMS bildirimleri için telefon numarası gereklidir.");
    return;
  }

  try {
    const result = await api("/auth/profile", {
      method: "PUT",
      body: JSON.stringify({
        full_name: fullName,
        gender,
        phone,
        notification_pref: notificationPref,
        silence_enabled: silenceEnabled,
      }),
    });
    state.auth.user = result.user;
    closeDialog();
    showToast("Profil ve bildirim ayarların kaydedildi.");
    maybePromptPhoneVerification();
  } catch (error) {
    showAuthError(error.message);
  }
}

function showForgotPassword() {
  const dialog = document.getElementById("productDialog");
  const content = document.getElementById("dialogContent");
  const currentEmail = document.getElementById("authEmail")?.value.trim() || "";

  content.innerHTML = `
    <div class="dialog-body auth-dialog">
      <p class="eyebrow">ŞİFRE YENİLEME</p>
      <h2>Hesabına yeniden ulaş.</h2>
      <p class="auth-copy">E-posta adresini yaz. Sana yeni şifre belirleyebileceğin güvenli bir bağlantı gönderelim.</p>
      <div class="manual-fields">
        <label class="manual-field">
          <span>E-posta</span>
          <input id="resetEmail" type="email" autocomplete="email" value="${escapeHtml(currentEmail)}" placeholder="ornek@email.com">
        </label>
      </div>
      <p class="dialog-error" id="authError" hidden></p>
      <div class="dialog-actions">
        <button class="secondary-button" type="button" onclick="showAccount()">Geri dön</button>
        <button class="primary-button" type="button" onclick="sendPasswordReset()">
          <i data-lucide="mail"></i>
          Bağlantı gönder
        </button>
      </div>
    </div>
  `;

  if (!dialog.open) dialog.showModal();
  lucide.createIcons();
  document.getElementById("resetEmail")?.focus();
}

async function sendPasswordReset() {
  const email = document.getElementById("resetEmail")?.value.trim();
  if (!email) {
    showAuthError("Geçerli bir e-posta adresi yaz.");
    return;
  }

  try {
    const result = await api("/auth/forgot-password", {
      method: "POST",
      body: JSON.stringify({ email }),
    });
    showToast(result.message || "Şifre yenileme bağlantısı gönderildi.");
    closeDialog();
  } catch (error) {
    showAuthError(error.message);
  }
}

function readRecoverySession() {
  if (!window.location.hash) return null;

  const params = new URLSearchParams(window.location.hash.slice(1));
  if (params.get("type") !== "recovery") return null;

  const accessToken = params.get("access_token");
  if (!accessToken) return null;

  return {
    accessToken,
    refreshToken: params.get("refresh_token"),
  };
}

function showPasswordReset(recoverySession) {
  const dialog = document.getElementById("productDialog");
  const content = document.getElementById("dialogContent");
  state.passwordRecovery = recoverySession;

  content.innerHTML = `
    <div class="dialog-body auth-dialog">
      <p class="eyebrow">YENİ ŞİFRE</p>
      <h2>Yeni şifreni belirle.</h2>
      <p class="auth-copy">En az 8 karakterli, başka hesaplarında kullanmadığın bir şifre seç.</p>
      <div class="manual-fields">
        <label class="manual-field">
          <span>Yeni şifre</span>
          <input id="newPassword" type="password" autocomplete="new-password" minlength="8" placeholder="En az 8 karakter">
        </label>
        <label class="manual-field">
          <span>Yeni şifre tekrar</span>
          <input id="newPasswordConfirm" type="password" autocomplete="new-password" minlength="8" placeholder="Şifreni tekrar yaz">
        </label>
      </div>
      <p class="dialog-error" id="authError" hidden></p>
      <button class="primary-button auth-submit-button" type="button" onclick="submitPasswordReset()">
        <i data-lucide="key-round"></i>
        Şifreyi yenile
      </button>
    </div>
  `;

  dialog.showModal();
  lucide.createIcons();
}

async function submitPasswordReset() {
  const password = document.getElementById("newPassword")?.value || "";
  const confirmation = document.getElementById("newPasswordConfirm")?.value || "";
  const recovery = state.passwordRecovery;

  if (!recovery?.accessToken) {
    showAuthError("Şifre yenileme bağlantısı geçersiz veya süresi dolmuş.");
    return;
  }
  if (password.length < 8) {
    showAuthError("Yeni şifre en az 8 karakter olmalı.");
    return;
  }
  if (password !== confirmation) {
    showAuthError("Yazdığın şifreler birbiriyle eşleşmiyor.");
    return;
  }

  try {
    const result = await api("/auth/reset-password", {
      method: "POST",
      body: JSON.stringify({
        access_token: recovery.accessToken,
        refresh_token: recovery.refreshToken,
        password,
      }),
    });

    history.replaceState(null, "", `${window.location.pathname}${window.location.search}`);
    state.passwordRecovery = null;
    state.auth = {
      enabled: true,
      authenticated: true,
      user: result.user,
    };
    renderAccountButton();
    closeDialog();
    showToast("Şifren yenilendi. Hesabına giriş yapıldı.");
  } catch (error) {
    showAuthError(error.message);
  }
}

async function submitAuth(mode) {
  const email = document.getElementById("authEmail")?.value.trim();
  const password = document.getElementById("authPassword")?.value || "";

  if (!email || password.length < 8) {
    showAuthError("Geçerli e-posta ve en az 8 karakterli şifre gerekli.");
    return;
  }

  if (mode === "signup") {
    const passwordConfirm = document.getElementById("authPasswordConfirm")?.value || "";
    if (password !== passwordConfirm) {
      showAuthError("Yazdığın şifreler birbiriyle eşleşmiyor.");
      return;
    }
  }

  try {
    const payload = { email, password };

    const result = await api(`/auth/${mode}`, {
      method: "POST",
      body: JSON.stringify(payload),
    });

    if (result.requires_email_confirmation) {
      showAuthSuccess("Hesabın oluşturuldu! E-posta adresine bir onay bağlantısı gönderdik. Linke tıklayınca otomatik giriş yapılacak, kalan bilgilerini (ad soyad, telefon) orada birkaç adımda tamamlarsın.");
      return;
    }

    state.auth = {
      enabled: true,
      authenticated: true,
      user: result.user,
    };
    renderAccountButton();
    handleCategoryChange();
    closeDialog();
    await loadProducts();
    await loadCartFromBackend();
    showToast(mode === "signup" ? "Hesabın oluşturuldu." : "Giriş yapıldı.");
    if (mode === "signup") {
      showAccount();
    } else {
      maybePromptPhoneVerification();
    }
  } catch (error) {
    showAuthError(error.message);
  }
}

function showAuthError(message) {
  const successBox = document.getElementById("authSuccess");
  if (successBox) successBox.hidden = true;

  const errorBox = document.getElementById("authError");
  if (!errorBox) return;
  errorBox.textContent = message;
  errorBox.hidden = false;
}

function showAuthSuccess(message) {
  const errorBox = document.getElementById("authError");
  if (errorBox) errorBox.hidden = true;

  const successBox = document.getElementById("authSuccess");
  if (!successBox) return;
  successBox.textContent = message;
  successBox.hidden = false;
}

async function logoutAccount() {
  try {
    await api("/auth/logout", { method: "POST" });
    state.auth = { enabled: true, authenticated: false, user: null };
    renderAccountButton();
    closeDialog();
    await loadProducts();
    showToast("Çıkış yapıldı.");
  } catch (error) {
    showToast(error.message);
  }
}

function apiErrorMessage(data, status) {
  const detail = data?.detail ?? data?.message ?? data;
  if (typeof detail === "string" && detail.trim()) return detail;
  if (detail && typeof detail.message === "string") return detail.message;
  if (Array.isArray(detail)) {
    return detail
      .map((item) => item?.msg || item?.message || String(item))
      .join(" ");
  }
  return `İşlem tamamlanamadı (HTTP ${status}).`;
}

function proxiedImageUrl(url) {
  // Kendi sunucumuzdaki gorseller (/static/...) proxy'ye gerek duymaz;
  // image-proxy yalnizca harici http(s) adreslerini kabul ediyor (400).
  if (typeof url === "string" && url.startsWith("/") && !url.startsWith("//")) return url;
  return `/image-proxy?url=${encodeURIComponent(url)}`;
}

function imageFallback(element, icon = "package-search") {
  const placeholder = document.createElement("span");
  placeholder.className = "product-placeholder";
  placeholder.innerHTML = `<i data-lucide="${icon}"></i>`;
  element.replaceWith(placeholder);
  lucide.createIcons();
}

/* ── Ortak Skeleton Loader & Asenkron Hata/Tekrar Dene (audit #54) ────────── */
function renderSkeletonCards(container, count = 4) {
  if (!container) return;
  const items = Array.from({ length: count }, () =>
    `<div class="skeleton-card" aria-hidden="true"><div class="skeleton-title"></div><div class="skeleton-price"></div><div class="skeleton-row" style="height:12px;margin-top:8px;"></div></div>`
  ).join("");
  container.innerHTML = `<div class="skeleton-grid" aria-busy="true">${items}</div>`;
}

function renderAsyncErrorBox(container, message, retryFnExpr) {
  if (!container) return;
  container.innerHTML = `
    <div class="async-error-box" role="alert">
      <p>${escapeHtml(message || "Veriler şu anda yüklenemedi.")}</p>
      <button type="button" class="secondary-button" onclick="${retryFnExpr}">Tekrar Dene</button>
    </div>`;
}

async function loadProducts(signal = null) {
  const grid = document.getElementById("dealGrid");
  if (grid) {
    renderSkeletonCards(grid, 4);
  }

  try {
    state.products = await api("/api/opportunities", { signal: null, timeoutMs: 15000 });
    try {
      localStorage.setItem("almadan_products_cache", JSON.stringify(state.products));
    } catch (e) { /* depolama dolu olabilir, sessiz geç */ }
    renderAll();
  } catch (error) {
    console.error("loadProducts hatası:", error);
    if (!navigator.onLine && renderOfflineCachedProducts()) return;
    if (grid) {
      renderAsyncErrorBox(grid, "Takip edilen ürünler yüklenemedi veya zaman aşımına uğradı.", "loadProducts()");
    }
    renderFallbackOpportunities();
  }
}

// Çevrimdışıyken sunucudan taze veri alınamazsa, en son başarılı yüklemede
// localStorage'a kaydedilen fiyatları gösteren basit bir fallback.
function renderOfflineCachedProducts() {
  let cached = [];
  try {
    cached = JSON.parse(localStorage.getItem("almadan_products_cache") || "[]");
  } catch (e) {
    cached = [];
  }
  if (!cached || cached.length === 0) return false;

  state.products = cached;
  renderAll();

  const grid = document.getElementById("dealGrid");
  if (grid) {
    const banner = document.createElement("div");
    banner.className = "offline-cache-banner";
    banner.setAttribute("role", "status");
    banner.innerHTML = `<i data-lucide="wifi-off" style="width:14px;height:14px;"></i> Çevrimdışısın — son bilinen fiyatlar gösteriliyor, güncel olmayabilir.`;
    grid.parentNode.insertBefore(banner, grid);
    lucide.createIcons();
  }
  return true;
}

// Radar boşken gösterilen popüler aramalar. Eskiden burada sabit kodlu
// fiyat/indirim/puan ("51.499 ₺", "-%10", "⚡ 94/100", "Son 30 günün en
// düşüğü", "GERÇEK FIRSAT") vardı: canlı veri değildi ve "Radara Ekle" bu
// uydurma fiyatı takip listesine yazıyordu. Artık yalnız canlı karşılaştırma
// başlatan kısayollar; fiyatlar arama sonucunda mağazalardan gelir.
const ALMADAN_SHOWCASE_DEALS = [
  {
    title: "iPhone 15 128 GB (Resmi Distribütör)",
    query: "iPhone 15 128 GB",
    storeSummary: "Amazon · Hepsiburada · Trendyol",
    categoryLabel: "TEKNOLOJİ",
    icon: "smartphone",
  },
  {
    title: "Philips Airfryer XXL HD9650/90 Fritöz",
    query: "Philips Airfryer XXL",
    storeSummary: "Hepsiburada · Trendyol · Teknosa",
    categoryLabel: "EV & MUTFAK",
    icon: "flame",
  },
  {
    title: "Yudum Ayçiçek Yağı 5 L Pet/Teneke",
    query: "Yudum Ayçiçek Yağı 5 L",
    storeSummary: "Migros · CarrefourSA · BİM · ŞOK",
    categoryLabel: "MARKET & GIDA",
    icon: "shopping-basket",
  },
  {
    title: "Bej Su İtici Klasik Trençkot & Dış Giyim",
    query: "Bej Trençkot",
    storeSummary: "Boyner · Zara · Mavi · Trendyol",
    categoryLabel: "MODA & KAPSÜL",
    icon: "shirt",
  },
  {
    title: "Stanley Quencher Pipetli Termos 1.18 L",
    query: "Stanley Termos 1.18 L",
    storeSummary: "Trendyol · Amazon · Hepsiburada",
    categoryLabel: "OUTDOOR & YAŞAM",
    icon: "cup-soda",
  },
  {
    title: "La Roche-Posay Anthelios UVmune 400 SPF50+",
    query: "La Roche Posay Güneş Kremi",
    storeSummary: "Gratis · Rossmann · Watsons · Amazon",
    categoryLabel: "KOZMETİK & BAKIM",
    icon: "sparkles",
  }
];

function renderShowcaseDealsGrid(grid) {
  if (!grid) return;
  grid.innerHTML = `
    <p class="showcase-intro" style="grid-column:1/-1;margin:0 0 4px;font-size:13px;color:var(--ink-2);">
      Takip listen boş. Popüler ürünlerin güncel fiyatlarını tek tıkla mağazalar arasında karşılaştır; beğendiğini sonuç ekranından radara ekleyebilirsin.
    </p>` + ALMADAN_SHOWCASE_DEALS.map((item) => `
      <article class="deal-card showcase-deal-card">
        <div class="deal-image showcase-deal-visual">
          <div class="showcase-icon-orb" style="background:var(--green-bg);color:var(--green-ink);">
            <i data-lucide="${item.icon}"></i>
          </div>
          <span class="showcase-cat-tag">${escapeHtml(item.categoryLabel)}</span>
        </div>
        <div class="deal-body">
          <p class="source-name"><span>🏪 ${escapeHtml(item.storeSummary)}</span></p>
          <h3>${escapeHtml(item.title)}</h3>
          <button type="button" class="card-button" style="margin-top:14px;background:var(--green);color:var(--paper,#fff);border-color:var(--green);" onclick="triggerSuggestionSearch(${inlineJsArg(item.query)})">
            <i data-lucide="scan-search" style="width:14px;height:14px;margin-right:4px;"></i> Güncel Fiyatları Kıyasla
          </button>
        </div>
      </article>
    `).join("");
  lucide.createIcons();
}

function renderFallbackOpportunities() {
  const grid = document.getElementById("dealGrid");
  if (!grid) return;
  renderShowcaseDealsGrid(grid);
}

function renderAll() {
  renderDeals();
  renderTracking();
  renderSavings();
  loadRecommendations();
  renderRecentlyViewed();
  lucide.createIcons();
}

function renderDeals() {
  const grid = document.getElementById("dealGrid");
  if (!grid) return;
  const products = [...state.products].sort((a, b) => b.deal_score - a.deal_score).slice(0, 6);

  if (!products.length) {
    renderShowcaseDealsGrid(grid);
    return;
  }

  grid.innerHTML = products.map((product) => {
    const discountPercent = product.discount_analysis?.discount_percent || 0;
    const discountBadge = discountPercent > 0
      ? `<span class="discount-badge">-%${discountPercent}</span>`
      : "";
    const forecast = product.discount_forecast;
    const forecastBadge = forecast?.status === "ready"
      ? `<span class="forecast-chip">%${forecast.probability} · 7 gün</span>`
      : `<span class="forecast-chip muted">Fiyat izleniyor</span>`;
    return `
    <article class="deal-card">
      <div class="deal-image">
        ${productImage(product)}
        <span class="score-badge">⚡ ${product.deal_score}/100</span>
        ${discountBadge}
      </div>
      <div class="deal-body">
        <p class="source-name">${escapeHtml(storeDisplayName(product.source))}</p>
        <h3>${escapeHtml(product.title)}</h3>
        ${forecastBadge}
        <div class="price-row" style="margin-top:12px;">
          <span class="price">${currency.format(product.current_price)}</span>
          <span class="verdict ${product.verdict === "bekle" ? "wait" : ""}">${escapeHtml(product.verdict)}</span>
        </div>
        <button class="card-button" onclick="openProduct('${product.id}')">Fiyat Analizini Gör</button>
      </div>
    </article>
  `;
  }).join("");
}

function renderTracking() {
  const list = document.getElementById("trackingList");
  document.getElementById("trackingCount").textContent = `${state.products.length} ürün`;

  if (!state.products.length) {
    list.innerHTML = `<div class="empty-state">Henüz takip edilen ürün yok.</div>`;
    return;
  }

  list.innerHTML = state.products.map((product) => {
    const firstPrice = product.price_history[0]?.price || product.current_price;
    const difference = firstPrice - product.current_price;
    const diffPercent = firstPrice > 0 ? ((difference / firstPrice) * 100).toFixed(1) : 0;
    const discountPercent = product.discount_analysis?.discount_percent || 0;
    const forecast = product.discount_forecast;
    const priceChangeHtml = difference > 0.5
      ? `<span class="price-change-down">▼ %${diffPercent} düştü</span>`
      : difference < -0.5
        ? `<span class="price-change-up">▲ %${Math.abs(diffPercent)} arttı</span>`
        : `<span style="font-size:11px; color:var(--ink-2);">Değişmedi</span>`;
    return `
      <button class="tracking-item" onclick="openProduct('${product.id}')">
        <span class="tracking-thumb">${productImage(product)}</span>
        <span class="tracking-copy">
          <h3>${escapeHtml(product.title)}</h3>
          <p>${escapeHtml(storeDisplayName(product.source))} · ${product.price_history.length} fiyat kaydı</p>
          <span class="check-status">
            <span class="status-dot ${escapeHtml(product.last_check_status || "pending")}"></span>
            ${escapeHtml(checkStatusText(product))}
          </span>
          <span class="tracking-forecast">
            ${forecast?.status === "ready"
              ? `7 günlük indirim ihtimali: %${forecast.probability}`
              : escapeHtml(forecast?.message || "Tahmin için fiyat geçmişi bekleniyor.")}
          </span>
        </span>
        <span class="tracking-price">
          <strong>${currency.format(product.current_price)}</strong>
          ${isFeatureEnabled("price_sparkline") ? renderInlineSparklineSvg(product.price_history) : ""}
          <span>${difference > 0 ? currency.format(difference) + " düştü" : "Takipte"}</span>
          ${discountPercent > 0 ? `<span class="discount-badge" style="position: static; display: inline-block; margin-top: 4px; padding: 2px 5px; font-size: 10px;">-%${discountPercent}</span>` : ""}
        </span>
      </button>
    `;
  }).join("");
}

function renderSavings() {
  const emptyState = document.getElementById("savingsEmptyState");
  const dashboardContent = document.getElementById("savingsDashboardContent");
  const isEmpty = state.products.length === 0;
  if (emptyState) emptyState.classList.toggle("hidden", !isEmpty);
  if (dashboardContent) dashboardContent.classList.toggle("hidden", isEmpty);
  if (isEmpty) return;

  const totalSavings = state.products.reduce((total, product) => {
    const firstPrice = product.price_history[0]?.price || product.current_price;
    return total + Math.max(0, firstPrice - product.current_price);
  }, 0);

  const buySignals = state.products.filter((product) => product.verdict === "al").length;
  const bestScore = state.products.reduce((best, product) => Math.max(best, product.deal_score), 0);

  document.getElementById("totalSavings").textContent = currency.format(totalSavings);
  document.getElementById("trackedStat").textContent = state.products.length;
  document.getElementById("buyStat").textContent = buySignals;
  document.getElementById("bestScoreStat").textContent = bestScore;
  renderSavingsBadge(totalSavings);
  renderSavingsCharts();
}

const SAVINGS_BADGE_TIERS = [
  { min: 500, label: "Tasarruf Ustası", icon: "🏆" },
  { min: 250, label: "Fiyat Avcısı", icon: "🥈" },
  { min: 100, label: "Akıllı Alıcı", icon: "🥉" },
  { min: 1,   label: "Yeni Başlangıç", icon: "🌱" },
];

function renderSavingsBadge(totalSavings) {
  const el = document.getElementById("savingsBadge");
  if (!el) return;
  const tier = SAVINGS_BADGE_TIERS.find((t) => totalSavings >= t.min);
  if (!tier) {
    el.classList.add("hidden");
    el.textContent = "";
    return;
  }
  el.classList.remove("hidden");
  el.textContent = `${tier.icon} ${tier.label}`;
  el.setAttribute("aria-label", `Tasarruf rozeti: ${tier.label}`);
}

function destroyChart(name) {
  if (!state.charts[name]) return;
  state.charts[name].destroy();
  delete state.charts[name];
}

async function renderSavingsCharts() {
  if (state.activeView !== "savings") return;
  await ensureChartJs();

  const productCanvas = document.getElementById("savingsProductChart");
  const categoryCanvas = document.getElementById("spendingCategoryChart");
  if (!productCanvas || !categoryCanvas) return;

  const productSavings = state.products
    .map((product) => ({
      label: product.title.length > 24 ? `${product.title.slice(0, 24)}…` : product.title,
      value: Math.max(
        0,
        (product.price_history[0]?.price || product.current_price) - product.current_price,
      ),
    }))
    .sort((a, b) => b.value - a.value)
    .slice(0, 6);

  const categoryTotals = {};
  state.products.forEach((product) => {
    const category = getItemCategory(product.title);
    categoryTotals[category] = (categoryTotals[category] || 0) + product.current_price;
  });

  const categoryLabels = {
    grocery: "Market",
    electronics: "Elektronik",
    fashion: "Giyim",
    cosmetics: "Kozmetik",
    supplement: "Takviye",
  };
  const chartText = state.theme !== "light" ? "#c8cec8" : "#687068";
  const chartGrid = state.theme !== "light" ? "#2b3036" : "#e2e6df";

  destroyChart("products");
  destroyChart("categories");

  state.charts.products = new Chart(productCanvas, {
    type: "bar",
    data: {
      labels: productSavings.length
        ? productSavings.map((item) => item.label)
        : ["Henüz veri yok"],
      datasets: [{
        label: "Tasarruf",
        data: productSavings.length ? productSavings.map((item) => item.value) : [0],
        backgroundColor: "#287a50",
        borderRadius: 6,
      }],
    },
    options: {
      responsive: true,
      maintainAspectRatio: false,
      plugins: { legend: { display: false } },
      scales: {
        x: { ticks: { color: chartText }, grid: { display: false } },
        y: { ticks: { color: chartText }, grid: { color: chartGrid } },
      },
    },
  });

  const categoryEntries = Object.entries(categoryTotals);
  state.charts.categories = new Chart(categoryCanvas, {
    type: "doughnut",
    data: {
      labels: categoryEntries.length
        ? categoryEntries.map(([category]) => categoryLabels[category] || category)
        : ["Henüz veri yok"],
      datasets: [{
        data: categoryEntries.length ? categoryEntries.map(([, value]) => value) : [1],
        backgroundColor: ["#287a50", "#3979a8", "#c45243", "#8e5fa2", "#d39a32"],
        borderWidth: 0,
      }],
    },
    options: {
      responsive: true,
      maintainAspectRatio: false,
      cutout: "66%",
      plugins: {
        legend: {
          position: "bottom",
          labels: { color: chartText, boxWidth: 10 },
        },
      },
    },
  });
}

async function loadReceipts(month = "", signal = null) {
  const monthFilter = document.getElementById("receiptMonthFilter");
  if (monthFilter && !monthFilter.value) {
    monthFilter.value = new Date().toISOString().slice(0, 7);
  }
  const selectedMonth = month || monthFilter?.value || "";
  const historyEl = document.getElementById("receiptHistoryList");
  if (historyEl) renderSkeletonCards(historyEl, 3);
  try {
    const result = await api(
      `/api/receipts${selectedMonth ? `?month=${encodeURIComponent(selectedMonth)}` : ""}`,
      { signal: null, timeoutMs: 15000 }
    );
    state.receipts = result.receipts || [];
    state.receiptSummary = result.summary || null;
    renderReceiptAnalytics();
    loadPersonalInflation();
  } catch (error) {
    console.error("loadReceipts hatası:", error);
    if (historyEl) {
      renderAsyncErrorBox(historyEl, "Fiş geçmişi yüklenemedi veya zaman aşımına uğradı.", `loadReceipts(${inlineJsArg(selectedMonth)})`);
    }
  }
}

function renderReceiptAnalytics() {
  const summary = state.receiptSummary || {};
  const totalElement = document.getElementById("receiptMonthTotal");
  if (!totalElement) return;

  totalElement.textContent = currency.format(Number(summary.total || 0));
  document.getElementById("receiptCountStat").textContent = summary.receipt_count || 0;

  const change = document.getElementById("receiptMonthChange");
  if (summary.change_percent === null || summary.change_percent === undefined) {
    change.textContent = "Önceki ay verisi yok";
  } else {
    const direction = summary.change_percent > 0 ? "arttı" : "azaldı";
    change.textContent = `Önceki aya göre %${Math.abs(summary.change_percent)} ${direction}`;
  }

  const stores = Object.entries(summary.store_totals || {});
  document.getElementById("receiptTopStore").textContent = stores[0]?.[0] || "-";
  document.getElementById("receiptTopStoreAmount").textContent = stores[0]
    ? currency.format(stores[0][1])
    : "Henüz veri yok";

  renderReceiptHistory();
  renderReceiptCharts();
  lucide.createIcons();
}

function renderReceiptHistory() {
  const container = document.getElementById("receiptHistoryList");
  if (!container) return;
  if (!state.receipts.length) {
    container.innerHTML = `<p class="empty-text">Bu ay için kaydedilmiş fiş yok.</p>`;
    return;
  }
  const paymentLabels = {
    unknown: "Ödeme belirtilmedi",
    card: "Kart",
    cash: "Nakit",
    meal_card: "Yemek kartı",
    other: "Diğer",
  };
  container.innerHTML = state.receipts.map((receipt) => `
    <article class="receipt-history-item">
      <div class="receipt-history-main">
        <div class="receipt-history-heading">
          <div>
            <h4>${escapeHtml(receipt.store)}</h4>
            <p>${formatReceiptDate(receipt.purchased_at)} · ${receipt.items?.length || 0} ürün ·
              ${paymentLabels[receipt.payment_method] || "Ödeme belirtilmedi"}</p>
          </div>
          <strong class="receipt-history-total">${currency.format(receipt.total || 0)}</strong>
        </div>
        <div class="receipt-history-products">
          ${(receipt.items || []).map((item) => `
            <div class="receipt-history-product">
              <span>${escapeHtml(item.title)}${Number(item.quantity || 1) > 1 ? ` × ${item.quantity}` : ""}</span>
              <strong>${currency.format(Number(item.price || 0) * Number(item.quantity || 1))}</strong>
            </div>
          `).join("")}
        </div>
      </div>
      <button type="button" class="icon-button light" onclick="deleteReceipt('${receipt.id}')"
        title="Fişi sil" aria-label="Fişi sil"><i data-lucide="trash-2"></i></button>
    </article>
  `).join("");
}

function formatReceiptDate(value) {
  if (!value) return "Tarih yok";
  return new Intl.DateTimeFormat("tr-TR", {
    day: "2-digit",
    month: "long",
    year: "numeric",
  }).format(new Date(value));
}

async function renderReceiptCharts() {
  if (state.activeView !== "savings") return;
  await ensureChartJs();
  const summary = state.receiptSummary || {};
  const monthlyCanvas = document.getElementById("receiptMonthlyChart");
  const storeCanvas = document.getElementById("receiptStoreChart");
  if (!monthlyCanvas || !storeCanvas) return;

  const monthlyEntries = Object.entries(summary.monthly_totals || {});
  const storeEntries = Object.entries(summary.store_totals || {}).slice(0, 7);
  const chartText = state.theme !== "light" ? "#c8cec8" : "#687068";
  const chartGrid = state.theme !== "light" ? "#2b3036" : "#e2e6df";

  destroyChart("receiptMonthly");
  destroyChart("receiptStores");

  state.charts.receiptMonthly = new Chart(monthlyCanvas, {
    type: "bar",
    data: {
      labels: monthlyEntries.length
        ? monthlyEntries.map(([key]) => key)
        : ["Henüz veri yok"],
      datasets: [{
        data: monthlyEntries.length ? monthlyEntries.map(([, value]) => value) : [0],
        backgroundColor: "#287a50",
        borderRadius: 6,
      }],
    },
    options: {
      responsive: true,
      maintainAspectRatio: false,
      plugins: { legend: { display: false } },
      scales: {
        x: { ticks: { color: chartText }, grid: { display: false } },
        y: { ticks: { color: chartText }, grid: { color: chartGrid } },
      },
    },
  });

  state.charts.receiptStores = new Chart(storeCanvas, {
    type: "doughnut",
    data: {
      labels: storeEntries.length ? storeEntries.map(([store]) => store) : ["Henüz veri yok"],
      datasets: [{
        data: storeEntries.length ? storeEntries.map(([, value]) => value) : [1],
        backgroundColor: ["#287a50", "#3979a8", "#d39a32", "#c45243", "#8e5fa2", "#4d9b8f", "#7b846f"],
        borderWidth: 0,
      }],
    },
    options: {
      responsive: true,
      maintainAspectRatio: false,
      cutout: "64%",
      plugins: {
        legend: {
          position: "bottom",
          labels: { color: chartText, boxWidth: 10 },
        },
      },
    },
  });
}

async function deleteReceipt(receiptId) {
  if (!window.confirm("Bu fişi harcama geçmişinden silmek istiyor musun?")) return;
  try {
    await api(`/api/receipts/${receiptId}`, { method: "DELETE" });
    showToast("Fiş silindi.");
    await loadReceipts(document.getElementById("receiptMonthFilter")?.value || "");
  } catch (error) {
    showToast(error.message);
  }
}

function extractFirstUrl(string) {
  const raw = String(string || "").trim();
  const match = raw.match(/((?:https?|trendyol|hepsiburada|n11):\/\/[^\s"'<>]+)/i);
  if (match) {
    return match[1].replace(/[.,;!)]+$/, "");
  }
  if (/^(?:www\.)?[a-z0-9-]+\.(?:com|com\.tr|net|org|co|gl|ly|eu)\/\S+/i.test(raw)) {
    return "https://" + raw.replace(/^\/+/, "");
  }
  return null;
}

function isUrl(string) {
  return Boolean(extractFirstUrl(string));
}

async function parseProduct(event) {
  event.preventDefault();
  const input = document.getElementById("productUrl");
  const submit = event.submitter || document.querySelector("#urlForm .primary-button");
  const val = input.value.trim();

  if (!val) return;

  // 1. Arayüzü anında güncelle (Zero-Blocking)
  submit.disabled = true;
  submit.innerHTML = `<span class="spinner"></span> İşleniyor...`;

  const overlay = document.getElementById("quantumScanOverlay");
  const progressText = document.getElementById("quantumScanProgress");

  const sConnect = document.getElementById("step-connect");
  const sCompare = document.getElementById("step-compare");
  const sSelect = document.getElementById("step-select");
  if (sConnect) {
    sConnect.style.color = "#c8d94a";
    sConnect.querySelector(".dot").style.background = "#c8d94a";
    sConnect.querySelector(".dot").style.boxShadow = "0 0 6px #c8d94a";
  }
  if (sCompare) {
    sCompare.style.color = "#556555";
    sCompare.querySelector(".dot").style.background = "#444";
    sCompare.querySelector(".dot").style.boxShadow = "none";
  }
  if (sSelect) {
    sSelect.style.color = "#556555";
    sSelect.querySelector(".dot").style.background = "#444";
    sSelect.querySelector(".dot").style.boxShadow = "none";
  }

  if (overlay) overlay.style.display = "flex";
  if (progressText) {
    progressText.innerText = "Ürün bilgilerini getiriyoruz…";
  }

  // 2. Arama işlemini asenkron olarak bir sonraki frame'de başlat
  requestAnimationFrame(() => {
    setTimeout(async () => {
      var t1 = setTimeout(() => {
        if (progressText) progressText.innerText = "Mağaza fiyatları karşılaştırılıyor…";
        if (sConnect) {
          sConnect.style.color = "#889888";
          sConnect.querySelector(".dot").style.background = "#287a50";
          sConnect.querySelector(".dot").style.boxShadow = "none";
        }
        if (sCompare) {
          sCompare.style.color = "#c8d94a";
          sCompare.querySelector(".dot").style.background = "#c8d94a";
          sCompare.querySelector(".dot").style.boxShadow = "0 0 6px #c8d94a";
        }
      }, 600);
      var t2 = setTimeout(() => {
        if (progressText) progressText.innerText = "En iyi teklifler seçiliyor…";
        if (sCompare) {
          sCompare.style.color = "#889888";
          sCompare.querySelector(".dot").style.background = "#287a50";
          sCompare.querySelector(".dot").style.boxShadow = "none";
        }
        if (sSelect) {
          sSelect.style.color = "#c8d94a";
          sSelect.querySelector(".dot").style.background = "#c8d94a";
          sSelect.querySelector(".dot").style.boxShadow = "0 0 6px #c8d94a";
        }
      }, 1300);

      try {
        // Barkod numarası mı girildi? (8, 12, 13 veya 14 haneli rakam)
        const digitsOnly = val.replace(/[\s\-]/g, "");
        if (/^\d{8}$|^\d{12,14}$/.test(digitsOnly)) {
          await searchByBarcode(digitsOnly);
          return;
        }
        const extractedUrl = extractFirstUrl(val);
        if (extractedUrl) {
          const parsed = await api("/parse-url", {
            method: "POST",
            body: JSON.stringify({ url: extractedUrl }),
            signal: null
          });
          // Link parse edilemediyse: eğer paylaşım metninde ürün adı varsa onunla ara, yoksa rehber aç
          if (!parsed.title && !parsed.price) {
            const textWithoutUrl = val.replace(extractedUrl, "").replace(/[^\w\sğüşıöçĞÜŞİÖÇ-]/g, " ").trim();
            if (textWithoutUrl.length >= 3) {
              await runTextProductSearch(textWithoutUrl, { overlay, progressText });
              return;
            }
            if (overlay) overlay.style.display = "none";
            submit.disabled = false;
            submit.innerHTML = `<i data-lucide="scan-search"></i> Fiyatları Karşılaştır`;
            showLinkGuide(true);
            return;
          }
          if (overlay) overlay.style.display = "none";
          if (parsed.title) {
            saveToSearchHistory(parsed.title);
          }
          showSellerSelectionDialog(parsed);
        } else {
          // URL değil — doğrudan ürün ismi ile çoklu mağaza araması çalıştır
          await runTextProductSearch(val, { overlay, progressText });
          return;
        }
      } catch (error) {
        console.error("parseProduct hatası:", error);

        // Önceden "yakın alternatifler getiriliyor" deyip boş sonuç
        // gösteriliyordu -- ağ hatası "ürün yok" gibi görünüyordu.
        showSearchError(val, error);
      } finally {
        clearTimeout(t1);
        clearTimeout(t2);
        if (overlay) overlay.style.display = "none";
        submit.disabled = false;
        submit.innerHTML = `<i data-lucide="scan-search"></i> Fiyatları Karşılaştır`;
        lucide.createIcons();
      }
    }, 0);
  });
}

// ── Admin Dashboard ─────────────────────────────────────────────────────────
const SEARCH_TIMEOUT_MS = 45000;

function showSearchError(query, error) {
  const dialog = document.getElementById("productDialog");
  const content = document.getElementById("dialogContent");
  const reason = error?.timeout
    ? "Mağazalar bu sefer geç yanıt verdi."
    : (error?.network ? error.message : "Arama tamamlanamadı.");
  if (!dialog || !content) { showToast(`${reason} Lütfen tekrar dene.`); return; }
  content.innerHTML = `
    <div class="dialog-body" style="text-align:center; padding:32px 20px; max-width:420px;" role="alert">
      <i data-lucide="wifi-off" style="width:40px; height:40px; color:var(--muted); margin-bottom:12px;"></i>
      <h2 style="margin-bottom:6px;">Sonuçlar getirilemedi</h2>
      <p style="color:var(--muted); font-size:14px; margin-bottom:18px;">${escapeHtml(reason)} Bu, ürünün bulunamadığı anlamına gelmiyor.</p>
      <button type="button" class="primary-button" id="searchRetryButton">Tekrar dene</button>
    </div>`;
  if (!dialog.open) dialog.showModal();
  document.getElementById("searchRetryButton")?.addEventListener("click", () => {
    closeDialog();
    runTextProductSearch(query).catch((err) => showSearchError(query, err));
  });
  if (window.lucide) lucide.createIcons();
}

async function runTextProductSearch(query, options = {}) {
  document.getElementById("searchSuggestDropdown")?.classList.add("hidden");
  const q = String(query || "").trim();
  if (!q) return;
  const digitsOnly = q.replace(/[\s\-]/g, "");
  if (/^\d{8}$|^\d{12,14}$/.test(digitsOnly)) {
    await searchByBarcode(digitsOnly);
    return;
  }
  saveToSearchHistory(q);

  const overlay = options.overlay || document.getElementById("quantumScanOverlay");
  const progressText = options.progressText || document.getElementById("quantumScanProgress");
  if (overlay) overlay.style.display = "flex";
  if (progressText) progressText.innerText = "Mağaza fiyatları karşılaştırılıyor…";

  const category = options.category || document.getElementById("searchCategorySelector")?.value || "general";
  const mode = document.getElementById("globalModeCheckbox")?.checked ? "global" : "hybrid";
  let searchUrl = `/api/search?query=${encodeURIComponent(q)}&category=${encodeURIComponent(category)}&mode=${encodeURIComponent(mode)}`;
  if (options.skip) searchUrl += "&skip_clarification=true";
  if (options.sort) searchUrl += `&sort=${encodeURIComponent(options.sort)}`;
  if (options.min_price != null && options.min_price !== "") searchUrl += `&min_price=${encodeURIComponent(options.min_price)}`;
  if (options.max_price != null && options.max_price !== "") searchUrl += `&max_price=${encodeURIComponent(options.max_price)}`;
  if (state.userCoords && mode !== "global") {
    searchUrl += `&lat=${state.userCoords.lat}&lon=${state.userCoords.lng}`;
  }

  syncSearchUrlParams(q, {
    category,
    sort: options.sort || "",
    min_price: options.min_price,
    max_price: options.max_price,
    skip: Boolean(options.skip),
  });

  try {
    const results = await api(searchUrl, { timeoutMs: SEARCH_TIMEOUT_MS });
    switchView("discover");
    showSearchResults(results);
  } finally {
    if (overlay) overlay.style.display = "none";
  }
}

async function showAdminDashboard() {
  const dialog = document.getElementById("productDialog");
  const content = document.getElementById("dialogContent");
  if (!dialog || !content) return;

  content.innerHTML = `<div class="dialog-body" style="max-width: 560px;"><p class="eyebrow" style="color:var(--green-ink);">YÖNETİCİ PANELİ</p><h2>Sistem İstatistikleri</h2><div id="adminStatsBody" style="margin-top:16px;"><span class="spinner"></span> Yükleniyor...</div></div>`;
  if (!dialog.open) dialog.showModal();
  lucide.createIcons();

  try {
    const stats = await api("/api/admin/stats?days=7");
    const { counts = {}, cache_hit_rate_pct = 0, total_searches = 0, avg_duration_ms = {}, daily = {} } = stats;

    const rows = [
      ["Cache Hit",      counts.cache_hit      || 0, "#38a169"],
      ["Cache Miss",     counts.cache_miss      || 0, "#e53e3e"],
      ["Proxy Kullanım", counts.proxy_used      || 0, "#3182ce"],
      ["Stale Fallback", counts.stale_fallback  || 0, "#d69e2e"],
    ];

    const barMax = Math.max(...rows.map(r => r[1]), 1);

    const dailyKeys = Object.keys(daily).sort();
    const dailyHtml = dailyKeys.map(day => {
      const d = daily[day] || {};
      const total = Object.values(d).reduce((a, b) => a + b, 0);
      return `<tr>
        <td style="padding:6px 8px; font-size:12px; color:var(--ink-light);">${day.slice(5)}</td>
        <td style="padding:6px 8px; font-size:12px; text-align:right;">${total}</td>
        <td style="padding:6px 8px; font-size:12px; text-align:right; color:#38a169;">${d.cache_hit || 0}</td>
        <td style="padding:6px 8px; font-size:12px; text-align:right; color:#3182ce;">${d.proxy_used || 0}</td>
      </tr>`;
    }).join("");

    document.getElementById("adminStatsBody").innerHTML = `
      <div style="display:grid; grid-template-columns:1fr 1fr; gap:12px; margin-bottom:20px;">
        <div style="background:rgba(40,122,80,0.07); border-radius:10px; padding:14px; text-align:center;">
          <div style="font-size:28px; font-weight:800; color:var(--green-ink);">${cache_hit_rate_pct}%</div>
          <div style="font-size:11px; color:var(--ink-light); margin-top:4px;">Cache Hit Oranı</div>
        </div>
        <div style="background:rgba(40,122,80,0.07); border-radius:10px; padding:14px; text-align:center;">
          <div style="font-size:28px; font-weight:800; color:var(--green-ink);">${total_searches}</div>
          <div style="font-size:11px; color:var(--ink-light); margin-top:4px;">Toplam Arama (7 gün)</div>
        </div>
      </div>

      <div style="margin-bottom:20px;">
        ${rows.map(([label, count, color]) => `
          <div style="margin-bottom:8px;">
            <div style="display:flex; justify-content:space-between; font-size:12px; margin-bottom:3px;">
              <span style="font-weight:600;">${label}</span>
              <span style="color:var(--ink-light);">${count}</span>
            </div>
            <div style="height:6px; background:var(--line); border-radius:3px; overflow:hidden;">
              <div style="height:100%; width:${Math.round(count / barMax * 100)}%; background:${color}; border-radius:3px; transition:width 0.5s;"></div>
            </div>
          </div>
        `).join("")}
      </div>

      ${dailyHtml ? `
        <p style="font-size:11px; font-weight:700; color:var(--ink-light); text-transform:uppercase; margin-bottom:8px;">Günlük Dağılım</p>
        <table style="width:100%; border-collapse:collapse; font-size:12px;">
          <thead>
            <tr style="border-bottom:1px solid var(--line);">
              <th style="padding:4px 8px; text-align:left; color:var(--ink-light);">Tarih</th>
              <th style="padding:4px 8px; text-align:right; color:var(--ink-light);">Toplam</th>
              <th style="padding:4px 8px; text-align:right; color:#38a169;">Hit</th>
              <th style="padding:4px 8px; text-align:right; color:#3182ce;">Proxy</th>
            </tr>
          </thead>
          <tbody>${dailyHtml}</tbody>
        </table>
      ` : ""}

      <div style="margin-top:16px; padding-top:12px; border-top:1px solid var(--line);">
        <p style="font-size:11px; color:var(--ink-light);">Ortalama Yanıt: Cache Hit ${avg_duration_ms.cache_hit || "—"}ms | Miss ${avg_duration_ms.cache_miss || "—"}ms</p>
      </div>
    `;
    lucide.createIcons();
  } catch (err) {
    const statsBody = document.getElementById("adminStatsBody");
    if (statsBody) {
      statsBody.textContent = `İstatistikler yüklenemedi: ${err.message}`;
      statsBody.style.color = "var(--muted)";
    }
  }
}

// URL'de ?admin=1 varsa admin paneline giden kısayol tuşu
if (new URLSearchParams(window.location.search).get("admin") === "1") {
  document.addEventListener("keydown", (e) => {
    if (e.key === "F2") showAdminDashboard();
  });
}
// ───────────────────────────────────────────────────────────────────────────

async function forceRefreshSearch(query, cacheKey) {
  const btn = document.getElementById("forceRefreshBtn");
  if (btn) {
    btn.disabled = true;
    btn.innerHTML = `<span class="spinner" style="width:13px;height:13px;border-width:2px;"></span> Güncelleniyor...`;
  }
  try {
    // 1. Cache'i sil
    if (cacheKey) {
      await api(`/api/cache?query=${encodeURIComponent(query)}`, { method: "DELETE" });
    }
    // 2. Taze arama yap
    const category = document.getElementById("searchCategorySelector")?.value || "general";
    const mode = document.getElementById("globalModeCheckbox")?.checked ? "global" : "hybrid";
    let searchUrl = `/api/search?query=${encodeURIComponent(query)}&category=${encodeURIComponent(category)}&mode=${encodeURIComponent(mode)}`;
    if (state.userCoords && mode !== "global") {
      searchUrl += `&lat=${state.userCoords.lat}&lon=${state.userCoords.lng}`;
    }
    const results = await api(searchUrl, { timeoutMs: SEARCH_TIMEOUT_MS });
    showSearchResults(results);
    showToast("Fiyatlar güncellendi.");
  } catch (err) {
    showToast("Güncelleme başarısız, mevcut sonuçlar gösteriliyor.");
    if (btn) {
      btn.disabled = false;
      btn.innerHTML = `<i data-lucide="refresh-cw" style="width:13px;height:13px;margin-right:4px;"></i>Fiyatı Güncelle`;
      lucide.createIcons();
    }
  }
}

// ── Yavaş mağaza ısıtması (Gratis, Watsons, Boyner...) ──────────────────────
// Vercel serverless, arama yanıtı döner dönmez sunucuyu dondurduğu için
// backend'in kendi background task'i canlıda yarıda kalıyordu. Çözüm:
// sonuçlar ekrana geldikten sonra frontend ayrı bir istekle /api/warm-slow-stores
// çağırır (o istek bitene kadar lambda canlı kalır), yeni mağaza sonucu
// geldiyse aynı arama sessizce tazelenir.
let _warmToken = 0;
async function warmSlowStoresAfterSearch(response) {
  if (!response || response._warmed || response.needs_clarification) return;
  const query = response.effective_query || response.query;
  if (!query || !response.cache_key) return;
  const category = response.category || "general";
  const token = ++_warmToken;
  try {
    const warm = await api("/api/warm-slow-stores", {
      method: "POST",
      body: JSON.stringify({ query, category }),
    });
    if (!warm || !warm.added || token !== _warmToken) return;

    // Yeni mağazalar cache'e yazıldı — kullanıcı hâlâ aynı sonuçlara
    // bakıyorsa listeyi sessizce tazele.
    const dialog = document.getElementById("productDialog");
    if (!dialog || !dialog.open) return;
    const url = `/api/search?query=${encodeURIComponent(query)}&category=${encodeURIComponent(category)}&mode=hybrid`;
    const fresh = await api(url);
    if (token !== _warmToken || !dialog.open) return;
    const oldCount = (response.products || []).length;
    if ((fresh.products || []).length > oldCount) {
      fresh._warmed = true;
      showSearchResults(fresh);
      showToast(`${warm.added} yeni mağaza sonucu eklendi`);
    }
  } catch {
    /* ısıtma başarısız olursa sessizce geç — mevcut sonuçlar etkilenmez */
  }
}

function renderMarketAnalysisBanner(analysis) {
  if (!analysis || !analysis.available) return "";

  const palette = {
    AL:    { bg: "rgba(22, 163, 74, 0.09)", border: "#16a34a", badgeBg: "#16a34a", text: "#15803d", icon: "🟢", label: "ALINIR (GERÇEK FIRSAT)" },
    MAKUL: { bg: "rgba(37, 99, 235, 0.08)", border: "#2563eb", badgeBg: "#2563eb", text: "#1d4ed8", icon: "🔵", label: "MAKUL FİYAT" },
    BEKLE: { bg: "rgba(217, 119, 6, 0.09)", border: "#d97706", badgeBg: "#d97706", text: "#b45309", icon: "🟡", label: "BEKLE / RADARA EKLE" },
    ALMA:  { bg: "rgba(220, 38, 38, 0.09)", border: "#dc2626", badgeBg: "#dc2626", text: "#b91c1c", icon: "🔴", label: "ALMA (ŞİŞİRİLMİŞ FİYAT)" },
  };
  // Genel aramada farkli modeller listeleniyorsa (backend heterogeneous=true)
  // tek bir firsat puani gostermek yaniltici -- notr "model sec" karti.
  const theme = analysis.heterogeneous
    ? { ...palette.MAKUL, icon: "🧭", label: "FARKLI MODELLER" }
    : (palette[analysis.verdict] || palette.MAKUL);

  const cheapStore = analysis.cheapest_store ? storeDisplayName(analysis.cheapest_store) : "En Ucuz";
  const highStore = analysis.highest_store ? storeDisplayName(analysis.highest_store) : "En Pahalı";

  const fakeWarningHtml = analysis.fake_discount_count > 0
    ? `<div style="margin-top:10px;padding:7px 10px;border-radius:6px;background:rgba(220,38,38,0.1);border:1px solid rgba(220,38,38,0.28);color:var(--danger-ink);font-size:11.5px;font-weight:700;display:flex;align-items:center;gap:6px;">
         <i data-lucide="shield-alert" style="width:14px;height:14px;flex-shrink:0;"></i>
         <span>Sahte İndirim Denetimi: ${analysis.fake_discount_count} satıcıda şişirilmiş eski fiyat tespit edildi!</span>
       </div>`
    : `<div style="margin-top:10px;padding:6px 10px;border-radius:6px;background:rgba(22,163,74,0.08);border:1px solid rgba(22,163,74,0.2);color:var(--ok-ink);font-size:11px;font-weight:600;display:flex;align-items:center;gap:6px;">
         <i data-lucide="shield-check" style="width:14px;height:14px;flex-shrink:0;"></i>
         <span>Sahte İndirim Denetimi: İncelenen ${analysis.store_count || 1} mağazada aldatıcı fiyat şişirmesi görülmedi.</span>
       </div>`;

  return `
    <div class="almadan-verdict-card" style="background:${theme.bg};border:1.5px solid ${theme.border};border-radius:10px;padding:14px;margin-bottom:14px;">
      <div style="display:flex;align-items:center;justify-content:space-between;gap:10px;flex-wrap:wrap;margin-bottom:8px;">
        <div style="display:flex;align-items:center;gap:8px;flex-wrap:wrap;">
          <span style="background:${theme.badgeBg};color:#fff;font-size:11px;font-weight:800;padding:4px 10px;border-radius:6px;letter-spacing:0.4px;">
            ${theme.icon} KARAR: ${escapeHtml(theme.label)}
          </span>
          ${analysis.heterogeneous ? "" : `<span style="font-size:12px;font-weight:800;color:${theme.text};background:rgba(255,255,255,0.75);padding:3px 8px;border-radius:6px;border:1px solid ${theme.border}44;">
            Fırsat Puanı: ${analysis.score}/100
          </span>`}
        </div>
        <span style="font-size:11px;font-weight:700;color:var(--muted);">
          ${analysis.store_count || 1} Mağaza · ${analysis.offer_count || 1} Fiyat Kıyaslandı
        </span>
      </div>

      <div style="font-size:13.5px;font-weight:800;color:var(--ink);margin-bottom:4px;">
        ${escapeHtml(analysis.headline || "")}
      </div>
      <p style="font-size:12px;color:var(--ink);opacity:0.88;margin:0 0 12px 0;line-height:1.45;">
        ${escapeHtml(analysis.summary || "")}
      </p>

      <div style="display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:6px;background:var(--surface-soft);padding:10px 6px;border-radius:8px;border:1px solid var(--line);">
        <div style="text-align:center;min-width:0;">
          <div style="font-size:10px;font-weight:700;color:var(--ok-ink);text-transform:uppercase;">En Ucuz</div>
          <div style="font-size:clamp(11.5px,3.2vw,14px);font-weight:800;color:var(--ok-ink);margin-top:2px;white-space:nowrap;">${currency.format(analysis.cheapest_price || 0)}</div>
          <div style="font-size:10px;color:var(--muted);white-space:nowrap;overflow:hidden;text-overflow:ellipsis;">${escapeHtml(cheapStore)}</div>
        </div>
        <div style="text-align:center;min-width:0;border-left:1px solid rgba(0,0,0,0.08);border-right:1px solid rgba(0,0,0,0.08);padding:0 4px;">
          <div style="font-size:10px;font-weight:700;color:var(--muted);text-transform:uppercase;">Medyan</div>
          <div style="font-size:clamp(11.5px,3.2vw,14px);font-weight:800;color:var(--ink);margin-top:2px;white-space:nowrap;">${currency.format(analysis.median_price || 0)}</div>
          <div style="font-size:10px;color:var(--muted);">Adil Değer</div>
        </div>
        <div style="text-align:center;min-width:0;">
          <div style="font-size:10px;font-weight:700;color:var(--danger-ink);text-transform:uppercase;">En Yüksek</div>
          <div style="font-size:clamp(11.5px,3.2vw,14px);font-weight:800;color:var(--danger-ink);margin-top:2px;white-space:nowrap;">${currency.format(analysis.highest_price || 0)}</div>
          <div style="font-size:10px;color:var(--muted);white-space:nowrap;overflow:hidden;text-overflow:ellipsis;">${escapeHtml(highStore)}</div>
        </div>
      </div>

      ${analysis.max_savings_tl >= 5 ? `
        <div style="margin-top:8px;font-size:12px;font-weight:800;color:var(--ok-ink);text-align:center;">
          💰 En ucuz mağazayı seçerek tam ${currency.format(analysis.max_savings_tl)} (%${Math.round(analysis.max_savings_pct || 0)}) tasarruf edersin!
        </div>
      ` : ""}
      ${fakeWarningHtml}
    </div>
  `;
}

function showSearchResults(response) {
  const dialog = document.getElementById("productDialog");
  const content = document.getElementById("dialogContent");

  window._lastSearchResponse = response;
  const allProducts = response.products || [];
  const activeStoreFilter = response._storeFilter || "ALL";
  // #104 + Faz 2: Market ve kozmetik sonuçlarında birim fiyat (₺/L, ₺/ml, ₺/kg, ₺/adet, ₺/yaprak, ₺/yıkama) varsayılan sıralama
  const _consumableUnits = new Set(["L", "ml", "kg", "adet", "yaprak", "yıkama", "rulo"]);
  const _unitCount = allProducts.filter(p => p.extra_info?.unit_price > 0 && _consumableUnits.has(p.extra_info?.unit)).length;
  const isConsumableDefault = isFeatureEnabled("unit_price_default_sort") && (
    (response.default_sort === "unit_asc" && _unitCount >= 2) ||
    ((response.category === "grocery" || response.category === "cosmetics") && _unitCount >= 2) ||
    (allProducts.length >= 2 && _unitCount >= Math.ceil(allProducts.length * 0.5))
  );
  const activeSortMode = response._sortMode || response.applied_sort || (isConsumableDefault ? "unit_asc" : "price_asc");

  let products = allProducts.slice();
  if (activeStoreFilter !== "ALL") {
    products = products.filter(p => String(p.source || "").toLowerCase() === activeStoreFilter);
  }
  // Yenilenmiş/outlet ürünler sorgu bunu istemedikçe sıfır ürünlerin
  // arkasına (ama stokta olmayanların önüne) dizilir; backend sıralamasıyla aynı.
  const queryWantsRefurb = /yenilen|refurb|outlet|ikinci el|2\. ?el/i.test(response.query || "");
  const refurbRank = (item) => (!queryWantsRefurb && (item.condition === "refurbished" || item.extra_info?.refurbished)) ? 1 : 0;
  if (activeSortMode === "price_asc") {
    products.sort((a, b) => (a.extra_info?.out_of_stock ? 1 : 0) - (b.extra_info?.out_of_stock ? 1 : 0) || refurbRank(a) - refurbRank(b) || (a.price || 0) - (b.price || 0));
  } else if (activeSortMode === "discount_desc") {
    const disc = (item) => (item.original_price && item.original_price > item.price && !item.extra_info?.fake_discount)
      ? (item.original_price - item.price) / item.original_price
      : 0;
    products.sort((a, b) => disc(b) - disc(a) || (a.price || 0) - (b.price || 0));
  } else if (activeSortMode === "unit_asc") {
    products.sort((a, b) => (a.extra_info?.unit_price || 999999) - (b.extra_info?.unit_price || 999999) || (a.price || 0) - (b.price || 0));
  }

  warmSlowStoresAfterSearch(response);
  const suggestion = response.suggestion;
  const originalQuery = response.query || "";

  if (response.needs_clarification && (response.guided_filter || response.clarification)) {
    const gf = response.guided_filter || response.clarification;
    openGuidedDisambiguationWizard(gf, response.category || gf.search_category || "general");
    return;
  }

  if (!allProducts || allProducts.length === 0) {
    let suggestionHtml = "";
    if (suggestion) {
      suggestionHtml = `
        <p style="margin-top: 16px; font-size: 15px; color: var(--ink);">
          Bunu mu demek istedin:
          <a href="#" style="color: var(--green-ink); font-weight: 700; text-decoration: underline;" onclick="event.preventDefault(); triggerSuggestionSearch(${inlineJsArg(suggestion)});">
            ${escapeHtml(suggestion)}
          </a>
        </p>
      `;
    }
    content.innerHTML = `
      <div class="dialog-body" style="text-align: center; padding: 40px 20px;">
        <i data-lucide="frown" style="width: 48px; height: 48px; color: var(--muted); margin-bottom: 16px;"></i>
        <h2>Arama Sonucu Bulunamadı</h2>
        <p style="color: var(--muted); margin-top: 8px;">"${escapeHtml(originalQuery)}" için alternatif satıcı veya fiyat bilgisi bulunamadı.</p>
        ${suggestionHtml}
        <button class="secondary-button" style="margin-top: 24px;" onclick="closeDialog()">Kapat</button>
      </div>
    `;
    if (!dialog.open) dialog.showModal();
    lucide.createIcons();
    return;
  }

  const isFallback = response.fallback_applied;
  const isStale = response.is_stale || products.some((p) => p.stale_cache);
  const staleAge = response.stale_age || (products.find((p) => p.stale_age) || {}).stale_age || "birkaç saat";
  const cacheKey = response.cache_key || "";

  const fallbackNoticeHtml = isStale
    ? `
      <div class="assistant-info-box" style="border-left: 3px solid #e6a817; background: rgba(230,168,23,0.07); margin-bottom: 16px; padding: 12px 14px;">
        <div class="stale-banner-inner" style="display: flex; align-items: center; justify-content: space-between; gap: 12px; flex-wrap: wrap;">
          <div style="flex: 1; min-width: 0;">
            <div style="color: #b8860b; font-weight: 700; display: flex; align-items: center; gap: 6px; font-size: 13px;">
              <i data-lucide="clock" style="width: 14px; height: 14px; flex-shrink: 0;"></i>
              ${staleAge} önceki fiyatlar
            </div>
            <div style="color: var(--ink); font-size: 12px; margin-top: 3px; line-height: 1.4;">
              Mağaza sunucularına ulaşılamadı. Fiyatlar güncellenmemiş olabilir.
            </div>
          </div>
          <button class="secondary-button" style="white-space: nowrap; font-size: 12px; padding: 7px 14px; height: auto; flex-shrink: 0; display: inline-flex; align-items: center;"
            onclick="forceRefreshSearch(${inlineJsArg(originalQuery)}, ${inlineJsArg(cacheKey)})">
            <i data-lucide="refresh-cw" style="width: 13px; height: 13px; margin-right: 5px;"></i>Tazele
          </button>
        </div>
      </div>
    `
    : isFallback
    ? `
      <div class="assistant-info-box" style="border-left: 3px solid var(--red); background: rgba(248, 215, 211, 0.1); margin-bottom: 16px;">
        <div class="assistant-info-title" style="color: #d9383a; font-weight: 700;">
          <i data-lucide="info"></i> Tam Eşleşme Bulunamadı
        </div>
        <div class="assistant-info-content" style="color: var(--ink);">
          "${escapeHtml(originalQuery)}" için tam eşleşen ürün bulunamadı. Sana en yakın popüler alternatifleri listeliyoruz.
        </div>
      </div>
    `
    : "";

  // Yarı-net sorgular için üstte 1-2 kritik kırılım hızlı seçim çipi (Faz 2)
  let refinementBarHtml = "";
  const refChips = Array.isArray(response.refinement_chips) ? response.refinement_chips : [];
  const budgetOpts = (response.guided_filter && Array.isArray(response.guided_filter.budget_options))
    ? response.guided_filter.budget_options
    : [];
  if (refChips.length > 0) {
    const catArg = response.category || response.guided_filter?.search_category || "general";
    refinementBarHtml = `
      <div class="guided-refinement-bar" role="region" aria-label="Akıllı hızlı daraltma">
        <div class="guided-refinement-title">
          <i data-lucide="sliders-horizontal" style="width:13px;height:13px;"></i>
          <span>Hızlı Netleştir:</span>
        </div>
        ${refChips.map(grp => `
          <div class="guided-refinement-row">
            <span class="guided-refinement-label">${escapeHtml(grp.group)}:</span>
            ${(grp.options || []).map(opt => `
              <button type="button" class="guided-chip guided-chip-sm"
                onclick="event.preventDefault(); resolveClarificationSearch(${inlineJsArg(opt.query)}, ${inlineJsArg(catArg)}, { sort: ${inlineJsArg(opt.sort || response.default_sort || "")} });">
                ${escapeHtml(opt.label)}
              </button>
            `).join("")}
          </div>
        `).join("")}
        ${budgetOpts.length > 0 ? `
          <div class="guided-refinement-row">
            <span class="guided-refinement-label">Bütçe:</span>
            ${budgetOpts.map(b => `
              <button type="button" class="guided-chip guided-chip-sm"
                onclick="event.preventDefault(); resolveClarificationSearch(${inlineJsArg(originalQuery)}, ${inlineJsArg(catArg)}, { skip: true, min_price: ${b.min_price ?? "null"}, max_price: ${b.max_price ?? "null"} });">
                ${escapeHtml(b.label)}
              </button>
            `).join("")}
          </div>
        ` : ""}
      </div>
    `;
  }

  // Dynamic search refinement chips for generic products
  const queryLower = originalQuery.toLowerCase().trim();
  let matchingKey = refChips.length === 0
    ? Object.keys(genericProductSizes).find(key => queryLower === key || queryLower === key + "sı" || queryLower === key + "su" || queryLower === key + "yu")
    : null;

  let sizeChipsHtml = "";
  if (matchingKey) {
    const chips = genericProductSizes[matchingKey];
    sizeChipsHtml = `
      <div class="search-refinement-chips" style="display: flex; gap: 8px; flex-wrap: wrap; margin-bottom: 16px; align-items: center; background: rgba(40, 122, 80, 0.05); padding: 8px 12px; border-radius: 8px; border: 1px solid rgba(40, 122, 80, 0.15);">
        <span style="font-size: 11px; font-weight: 700; color: var(--green-ink); margin-right: 4px;">EBAT HIZLI FİLTRE:</span>
        ${chips.map(sz => `
          <button type="button" class="secondary-button" style="padding: 4px 10px; border-radius: 12px; font-size: 10px; font-weight: 700; height: auto;" onclick="event.preventDefault(); triggerSuggestionSearch(${inlineJsArg(`${matchingKey} ${sz}`)});">
            ${escapeHtml(sz)}
          </button>
        `).join("")}
      </div>
    `;
  }

  let categoryHeaderHtml = renderMarketAnalysisBanner(response.market_analysis);

  // Kredi Kartı / Cüzdan Net Fiyat Hesaplayıcı
  const selectedCard = window._almadanSelectedCard || "none";
  const cardCampaigns = [
    { id: "none", label: "Standart Fiyat", rate: 0, cap: 0 },
    { id: "nays", label: "Nays (%10 İade)", rate: 0.10, cap: 250 },
    { id: "papara", label: "Papara (%5 İade)", rate: 0.05, cap: 150 },
    { id: "maximum", label: "Maximum (%5 Puan)", rate: 0.05, cap: 300 },
    { id: "world", label: "World (%5 Puan)", rate: 0.05, cap: 300 },
    { id: "bonus", label: "Bonus (%5 Bonus)", rate: 0.05, cap: 300 },
  ];
  window._almadanCardCampaigns = cardCampaigns;

  // Mağaza filtreleri ve sıralama barı
  const storeCounts = {};
  allProducts.forEach(p => {
    const k = String(p.source || "other").toLowerCase();
    storeCounts[k] = (storeCounts[k] || 0) + 1;
  });
  const storeKeys = Object.keys(storeCounts);
  const filterToolbarHtml = allProducts.length > 0 ? `
    <div style="display:flex;flex-direction:column;gap:8px;margin-bottom:14px;background:rgba(0,0,0,0.025);padding:10px;border-radius:8px;border:1px solid var(--line);">
      ${allProducts.length > 1 ? `
      <div style="display:flex;align-items:center;justify-content:space-between;gap:8px;flex-wrap:wrap;">
        <div style="display:flex;align-items:center;gap:6px;flex-wrap:wrap;">
          <span style="font-size:11px;font-weight:800;color:var(--muted);">SIRALA:</span>
          <button type="button" onclick="applySearchSortAndFilter('${escapeHtml(activeStoreFilter)}', 'price_asc')"
            style="font-size:11px;font-weight:700;padding:4px 9px;border-radius:6px;cursor:pointer;border:1px solid ${activeSortMode === 'price_asc' ? '#287a50' : 'var(--line)'};background:${activeSortMode === 'price_asc' ? '#287a50' : 'var(--surface)'};color:${activeSortMode === 'price_asc' ? '#fff' : 'var(--ink)'};">
            En Ucuz Fiyat
          </button>
          <button type="button" onclick="applySearchSortAndFilter('${escapeHtml(activeStoreFilter)}', 'discount_desc')"
            style="font-size:11px;font-weight:700;padding:4px 9px;border-radius:6px;cursor:pointer;border:1px solid ${activeSortMode === 'discount_desc' ? '#287a50' : 'var(--line)'};background:${activeSortMode === 'discount_desc' ? '#287a50' : 'var(--surface)'};color:${activeSortMode === 'discount_desc' ? '#fff' : 'var(--ink)'};">
            Gerçek İndirim Oranı
          </button>
          <button type="button" onclick="applySearchSortAndFilter('${escapeHtml(activeStoreFilter)}', 'unit_asc')"
            style="font-size:11px;font-weight:700;padding:4px 9px;border-radius:6px;cursor:pointer;border:1px solid ${activeSortMode === 'unit_asc' ? '#287a50' : 'var(--line)'};background:${activeSortMode === 'unit_asc' ? '#287a50' : 'var(--surface)'};color:${activeSortMode === 'unit_asc' ? '#fff' : 'var(--ink)'};">
            Birim Fiyat (₺/L · ml · kg · adet · yaprak · yıkama)${isConsumableDefault ? " ★" : ""}
          </button>
        </div>
      </div>` : ""}
      <div style="display:flex;align-items:center;gap:6px;flex-wrap:wrap;">
        <span style="font-size:11px;font-weight:800;color:var(--muted);">💳 KART NET FİYAT:</span>
        ${cardCampaigns.map(c => `
          <button type="button" class="card-campaign-pill" data-card-id="${c.id}" onclick="selectCardCampaign('${c.id}')"
            style="font-size:10.5px;font-weight:700;padding:3px 8px;border-radius:12px;cursor:pointer;border:1px solid ${selectedCard === c.id ? '#287a50' : 'var(--line)'};background:${selectedCard === c.id ? '#287a50' : 'var(--surface)'};color:${selectedCard === c.id ? '#fff' : 'var(--ink)'};">
            ${escapeHtml(c.label)}
          </button>
        `).join("")}
      </div>
      ${storeKeys.length > 1 ? `
        <div style="display:flex;align-items:center;gap:6px;flex-wrap:wrap;">
          <span style="font-size:11px;font-weight:800;color:var(--muted);">MAĞAZA:</span>
          <button type="button" onclick="applySearchSortAndFilter('ALL', '${escapeHtml(activeSortMode)}')"
            style="font-size:10.5px;font-weight:700;padding:3px 8px;border-radius:12px;cursor:pointer;border:1px solid ${activeStoreFilter === 'ALL' ? '#287a50' : 'var(--line)'};background:${activeStoreFilter === 'ALL' ? 'rgba(40,122,80,0.12)' : 'var(--surface)'};color:${activeStoreFilter === 'ALL' ? 'var(--green-ink)' : 'var(--ink)'};">
            Tümü (${allProducts.length})
          </button>
          ${storeKeys.map(sk => `
            <button type="button" onclick="applySearchSortAndFilter('${escapeHtml(sk)}', '${escapeHtml(activeSortMode)}')"
              style="font-size:10.5px;font-weight:700;padding:3px 8px;border-radius:12px;cursor:pointer;border:1px solid ${activeStoreFilter === sk ? '#287a50' : 'var(--line)'};background:${activeStoreFilter === sk ? 'rgba(40,122,80,0.12)' : 'var(--surface)'};color:${activeStoreFilter === sk ? 'var(--green-ink)' : 'var(--ink)'};">
              ${escapeHtml(storeDisplayName(sk))} (${storeCounts[sk]})
            </button>
          `).join("")}
        </div>
      ` : ""}
    </div>
  ` : "";
  categoryHeaderHtml += filterToolbarHtml;

  // Calculate cheapest valid price for nodes highlighting
  const validPrices = products.filter(p => !p.extra_info?.out_of_stock).map(p => p.price);
  const cheapestPrice = validPrices.length > 0 ? Math.min(...validPrices) : -1;

  window._lastSearchQuery = originalQuery;
  window._lastSearchCacheKey = cacheKey;

  content.innerHTML = `
    <style>
      .search-result-card {
        transition: all 0.2s cubic-bezier(0.22, 1, 0.36, 1);
      }
      .search-result-card:hover {
        border-color: var(--green) !important;
        box-shadow: 0 8px 24px rgba(40, 122, 80, 0.12);
        transform: translateY(-2px);
      }
    </style>
    <div class="dialog-body" style="max-width: 100%; width: 100%;">
      <div class="search-result-header" style="display: flex; align-items: center; justify-content: space-between; margin-bottom: 14px; padding-right: 36px; gap: 12px; flex-wrap: wrap;">
        <div>
          <p class="eyebrow" style="color: var(--green-ink); font-weight: 700; margin-bottom: 4px;">Karşılaştırma Sonuçları</p>
          <h2 style="margin: 0; font-size: 20px; padding-right: 0;">"${escapeHtml(originalQuery)}" İçin En İyi Teklifler</h2>
        </div>
        <button class="secondary-button" id="forceRefreshBtn" style="font-size: 12px; padding: 7px 13px; height: auto; flex-shrink: 0; white-space: nowrap; display: inline-flex; align-items: center; border-radius: 9px;"
          onclick="forceRefreshSearch(${inlineJsArg(originalQuery)}, ${inlineJsArg(cacheKey)})">
          <i data-lucide="refresh-cw" style="width: 13px; height: 13px; margin-right: 5px;"></i>Fiyatı Güncelle
        </button>
      </div>
      ${refinementBarHtml}
      ${sizeChipsHtml}
      ${fallbackNoticeHtml}
      ${categoryHeaderHtml}
      ${buildDynamicBrandFilterHtml(allProducts, originalQuery)}
      ${buildWarrantyFilterHtml(products)}
      <div id="searchResultsCardsList" style="display: flex; flex-direction: column; gap: 12px; max-height: 460px; overflow-y: auto; padding-right: 4px; margin-bottom: 18px;">
        ${products.map((item, index) => {
          const allLabels = [...(item.labels || [])];
          if (item.extra_info?.real_discount && !allLabels.includes("Gerçek Fırsat")) {
            allLabels.unshift("Gerçek Fırsat");
          }
          if (item.extra_info?.fake_discount && !allLabels.includes("Şişirilmiş İndirim")) {
            allLabels.unshift("Şişirilmiş İndirim");
          }
          if ((item.condition === "refurbished" || item.extra_info?.refurbished) && !allLabels.includes("Yenilenmiş")) {
            allLabels.unshift("Yenilenmiş");
          }
          if (item.extra_info?.warranty === "official") allLabels.push("Resmi Garanti");
          if (item.extra_info?.warranty === "importer") allLabels.push("İthalatçı Garantili");
          const colorList = Array.isArray(item.extra_info?.colors) ? item.extra_info.colors : [];
          if (colorList.length > 1) allLabels.push(`${colorList.length} renk`);
          const badgesHtml = allLabels.map(lbl => {
            let colorClass = "bg-gray";
            let badgeTitle = "";
            if (lbl === "En Ucuz") colorClass = "bg-green";
            if (lbl === "Gerçek Fırsat") colorClass = "bg-green";
            if (lbl === "En Yüksek İndirim") colorClass = "bg-red";
            if (lbl === "Hızlı Kargo") colorClass = "bg-blue";
            if (lbl === "En İyi Puan") colorClass = "bg-yellow";
            if (lbl === "Şişirilmiş İndirim") { colorClass = "bg-red"; badgeTitle = item.extra_info?.fake_discount_note || "Satıcı eski fiyatı piyasa ortalamasının çok üstünde göstermiş."; }
            if (lbl === "Şüpheli Fiyat") { colorClass = "bg-red"; badgeTitle = "Bu fiyat, ürünün geçmiş ortalama fiyatına göre anormal derecede düşük veya son anda yükseltilip indirim gösterilmiş olabilir. Satın almadan önce fiyat geçmişini kontrol et."; }
            if (lbl === "Birim Fiyat Riski") { colorClass = "bg-red"; badgeTitle = "Bu ürünün birim fiyatı (ör. ml/gr başına), aynı kategorideki diğer seçeneklere göre dezavantajlı."; }
            if (lbl === "Birim Fiyat Avantajı") colorClass = "bg-green";
            if (/^\d+ renk$/.test(lbl)) { badgeTitle = `Bu mağazada şu renkler de var: ${colorList.join(", ")}. Gösterilen fiyat en ucuz rengin fiyatı.`; }
            if (lbl === "Resmi Garanti") { colorClass = "bg-blue"; badgeTitle = "Mağaza başlığında Türkiye/resmi distribütör garantisi belirtilmiş. Satın almadan önce satıcı ve garanti belgesini mağazada kontrol et."; }
            if (lbl === "İthalatçı Garantili") { badgeTitle = "İthalatçı firma garantisi: üretici/resmi distribütör garantisinden farklıdır; servis ve garanti koşullarını mağazada kontrol et."; }
            if (lbl === "Yenilenmiş") { colorClass = "bg-yellow"; badgeTitle = "Yenilenmiş / ikinci el ürün (ör. A/B/C kalite, outlet). Sıfır ürünle aynı değildir; garanti ve kozmetik durumu mağazada kontrol et."; }
            const titleAttr = badgeTitle ? ` title="${escapeHtml(badgeTitle)}"` : "";
            return `<span class="analysis-status-badge ${colorClass}"${titleAttr} style="font-size: 10px; padding: 3px 7px; border-radius: 5px; font-weight: 800; text-transform: uppercase; cursor: ${badgeTitle ? "help" : "default"};">${escapeHtml(lbl)}</span>`;
          }).join(" ");

          const originalPriceHtml = item.original_price && item.original_price > item.price
            ? `<span style="text-decoration: line-through; color: var(--muted); font-size: 11.5px; margin-right: 6px; font-weight: 600;" class="price-display-original">${currency.format(item.original_price)}</span>`
            : `<span style="text-decoration: line-through; color: var(--muted); font-size: 11.5px; margin-right: 6px; display: none;" class="price-display-original"></span>`;

          const isOutOfStock = item.extra_info?.out_of_stock;
          const isCheapestNode = !isOutOfStock && item.price === cheapestPrice;
          const priceDisplayHtml = isOutOfStock
            ? `<strong style="font-size: 15px; color: var(--muted); font-style: italic;">Stokta Yok</strong>`
            : `<strong style="font-size: 17px; font-weight: 800; color: ${isCheapestNode ? 'var(--green-ink)' : 'var(--ink)'};" class="price-display-strong">${currency.format(item.price)}</strong>`;

          const storeLinkHtml = !isOutOfStock && item.url
            ? `<a href="${escapeHtml(addAffiliateTag(item.url, item.source))}" target="_blank" rel="sponsored nofollow noopener noreferrer"
                 class="secondary-button" style="padding: 7px 13px; font-size: 11.5px; font-weight: 700; height: auto; width: auto; border-radius: 8px; display: inline-flex; align-items: center; text-decoration: none;"
                 onclick="event.stopPropagation(); addToRecentlyViewed(state.searchResults[${index}]);">
                 <i data-lucide="external-link" style="width:12px; height:12px; margin-right:4px;"></i> Mağazaya Git
               </a>`
            : "";

          const whyMatchedText = `Bu ürün ${storeDisplayName(item.source)} mağazasındaki sonuçlar arasından "${originalQuery}" araması ile eşleştirildi.`;
          const whyMatchedHtml = `<span class="why-matched-icon" tabindex="0" role="img" title="${escapeHtml(whyMatchedText)}" aria-label="${escapeHtml(whyMatchedText)}">
              <i data-lucide="info" style="width:12px; height:12px;"></i>
            </span>`;

          const wrongMatchHtml = `<button type="button" class="wrong-match-link" onclick="event.stopPropagation(); reportWrongMatch(${index}, 'match');">
              Bu eşleşme yanlış
            </button><button type="button" class="wrong-match-link" onclick="event.stopPropagation(); reportWrongMatch(${index}, 'price');">
              Fiyat yanlış
            </button>`;

          const buttonHtml = isOutOfStock
            ? `<button class="primary-button" style="padding: 7px 13px; font-size: 11.5px; height: auto; width: auto; border-radius: 8px; background-color: #687068; border-color: #687068; color: #fff;" onclick="trackSearchResultProduct(this, ${index})">
                 <i data-lucide="bell" style="width:12px; height:12px; margin-right:4px;"></i> Stok Takibi
               </button>`
            : `<button class="primary-button" style="padding: 7px 13px; font-size: 11.5px; height: auto; width: auto; border-radius: 8px; background: var(--green); color: #fff;" onclick="trackSearchResultProduct(this, ${index})">
                 <i data-lucide="radar" style="width:12px; height:12px; margin-right:4px;"></i> Radara Ekle
               </button>`;

          const suspiciousWarningHtml = item.extra_info?.suspicious
            ? `<div title="Bu fiyat, ürünün geçmiş ortalama fiyatına göre anormal derecede düşük veya yanıltıcı bir indirim olabilir. Satın almadan önce fiyat geçmişini kontrol et." style="display: flex; align-items: center; gap: 4px; color: var(--red); font-size: 11px; margin-top: 6px; font-weight: 700; cursor: help;">
                 <i data-lucide="shield-alert" style="width: 13px; height: 13px; flex-shrink: 0;"></i> Şüpheli Fiyat Uyarısı!
               </div>`
            : item.extra_info?.fake_discount
            ? `<div style="display: flex; align-items: center; gap: 4px; color: var(--danger-ink); font-size: 11px; margin-top: 5px; font-weight: 700;">
                 <i data-lucide="alert-triangle" style="width: 12px; height: 12px; flex-shrink: 0;"></i> ${escapeHtml(item.extra_info.fake_discount_note || "Şişirilmiş eski fiyat / sözde indirim")}
               </div>`
            : "";
          const unitPriceHtml = item.extra_info?.unit_price && item.extra_info?.unit
            ? `<div class="unit-price-row ${item.extra_info.best_unit_price ? "best" : ""}">
                 ${currency.format(item.extra_info.unit_price)} / ${escapeHtml(item.extra_info.unit)}
               </div>`
            : "";

          let warrantyBadgeHtml = "";
          let isImporter = false;

          const nodeClasses = `quantum-node-card ${isCheapestNode ? 'cheapest-node-glow' : ''}`;
          const isLocal = item.delivery_type === "local";
          const borderStyle = isCheapestNode
            ? "border: 1.5px solid #16a34a !important; background: linear-gradient(135deg, rgba(22, 163, 74, 0.05) 0%, var(--surface, #fff) 100%); box-shadow: 0 4px 16px rgba(22, 163, 74, 0.08);"
            : "border: 1px solid var(--border, #dfe3dc) !important; background: var(--surface, #fff);";
          const brand = getStoreBrand(item.source);

          const verifiedText = (() => {
            const ts = item.fetchedAt || item.fetched_at;
            if (ts) {
              const parsedMs = Date.parse(ts);
              if (!Number.isNaN(parsedMs)) {
                const mins = Math.max(0, Math.floor((Date.now() - parsedMs) / 60000));
                if (mins < 2) return "Az önce doğrulandı";
                if (mins < 60) return `${mins} dk önce doğrulandı`;
                const hrs = Math.floor(mins / 60);
                if (hrs < 24) return `${hrs} saat önce doğrulandı`;
                return `${Math.floor(hrs / 24)} gün önce doğrulandı`;
              }
            }
            return item.verified_label || "";
          })();
          const freshnessChipHtml = verifiedText
            ? `<span class="freshness-stamp" style="font-size:10px;color:var(--ink-2);font-weight:600;display:inline-flex;align-items:center;gap:3px;opacity:0.85;" title="Fiyat doğrulama zamanı"><i data-lucide="clock" style="width:10px;height:10px;"></i>${escapeHtml(verifiedText)}</span>`
            : "";
          const matchGroupHtml = item.group_store_count >= 2
            ? `<span style="font-size:10px;font-weight:700;color:var(--green-ink);background:rgba(40,122,80,0.1);padding:2px 6px;border-radius:6px;" title="Aynı ürün birden fazla mağazada eşleştirildi">${item.group_store_count} mağazada eşleşti</span>`
            : "";

          return `
            <div class="search-result-card"
                 data-title-lower="${escapeHtml(foldTitleKey(String(item.title || "")))}"
                 data-warranty="${escapeHtml(item.extra_info?.warranty || "")}"
                 data-base-price="${item.price}"
                 data-base-original-price="${item.original_price || 0}"
                 data-is-importer="false"
                 style="display: flex; flex-direction: column; gap: 10px; padding: 14px 16px; ${borderStyle} border-radius: 14px;">
              <div style="display: flex; align-items: flex-start; gap: 12px;">
                <div style="width: 56px; height: 56px; flex-shrink: 0; border-radius: 10px; overflow: hidden; border: 1px solid var(--line); background: #f8faf8; display: flex; align-items: center; justify-content: center;">
                  ${item.image_url && item.image_url !== "/static/icon-192.png"
                    ? `<img src="${escapeHtml(proxiedImageUrl(item.image_url))}" alt="${escapeHtml(item.title)}" loading="lazy" style="width: 100%; height: 100%; object-fit: contain;" onerror="imageFallback(this, '${getStoreIcon(item.source, item.title)}')">`
                    : `<span style="width:100%; height:100%; display:grid; place-items:center; background:${brand.bg}; color:${brand.color}; font-weight:800; font-size:17px;">${escapeHtml(storeDisplayName(item.source).charAt(0).toUpperCase())}</span>`}
                </div>
                <div style="flex: 1; min-width: 0;">
                  <div style="display:flex;align-items:center;gap:6px;flex-wrap:wrap;margin-bottom:3px;">
                    <span style="display:inline-block;width:7px;height:7px;border-radius:50%;background:${brand.bg};flex-shrink:0;"></span>
                    <span class="source-name" style="font-size: 11px; font-weight: 700; text-transform: uppercase; color: var(--ink-2);">${escapeHtml(storeDisplayName(item.source))} ${whyMatchedHtml}</span>
                    ${freshnessChipHtml}
                    ${matchGroupHtml}
                  </div>
                  <h4 style="margin: 0 0 4px 0; font-size: 14px; font-weight: 700; line-height: 1.35; color: var(--ink); display: -webkit-box; -webkit-line-clamp: 2; -webkit-box-orient: vertical; overflow: hidden;" title="${escapeHtml(item.title)}">${escapeHtml(item.title)}</h4>
                  <div style="display:flex;align-items:center;gap:8px;flex-wrap:wrap;font-size:11px;color:var(--ink-2);">
                    ${item.delivery_time ? `<span>${escapeHtml(item.delivery_time)}</span>` : ""}
                    ${unitPriceHtml}
                  </div>
                  ${suspiciousWarningHtml}
                </div>
                <div style="text-align: right; flex-shrink: 0; display: flex; flex-direction: column; align-items: flex-end; gap: 3px;">
                  <div style="display:flex;align-items:center;gap:4px;">
                    ${favoriteButtonHtml(item)}
                    ${priceDisplayHtml}
                  </div>
                  ${originalPriceHtml}
                  <span class="net-card-price-badge" data-raw-price="${Number(item.price || 0)}" style="display:none; font-size:10.5px; font-weight:700; color:var(--ok-ink); background:rgba(22,163,74,0.12); padding:2px 6px; border-radius:6px;"></span>
                  ${(() => {
                    const t = item.price_trend;
                    if (!t) return "";
                    if (t.direction === "up")   return `<div class="price-trend-up"><i data-lucide="trending-up" style="width:11px;height:11px;flex-shrink:0;"></i>%${Math.abs(t.change_pct)} arttı (7g)</div>`;
                    if (t.direction === "down") return `<div class="price-trend-down"><i data-lucide="trending-down" style="width:11px;height:11px;flex-shrink:0;"></i>%${Math.abs(t.change_pct)} düştü (7g)</div>`;
                    return `<div class="price-trend-flat"><i data-lucide="minus" style="width:11px;height:11px;flex-shrink:0;"></i>Sabit (7g)</div>`;
                  })()}
                </div>
              </div>
              <div style="display: flex; align-items: center; justify-content: space-between; gap: 8px; flex-wrap: wrap; padding-top: 9px; border-top: 1px solid var(--border, #e6e4dd);">
                <div style="display: flex; align-items: center; gap: 5px; flex-wrap: wrap;">
                  ${badgesHtml}
                  ${wrongMatchHtml}
                  ${isFeatureEnabled("price_voting") ? `
                    <span class="vote-pill-group" style="display:inline-flex;gap:4px;align-items:center;margin-left:4px;">
                      <button type="button" class="wrong-match-link" title="Gerçek fırsat olarak oyla" onclick="event.stopPropagation(); voteProductOffer(${index}, 'real_deal', this);">🔥 Gerçek Fırsat</button>
                      <button type="button" class="wrong-match-link" title="Stok tükendi bildir" onclick="event.stopPropagation(); voteProductOffer(${index}, 'out_of_stock', this);">🚫 Stok Bitti</button>
                      <button type="button" class="wrong-match-link" title="Fiyat değişti bildir" onclick="event.stopPropagation(); voteProductOffer(${index}, 'price_changed', this);">🔄 Fiyat Değişti</button>
                    </span>
                  ` : ""}
                </div>
                <div style="display: flex; gap: 6px; flex-wrap: wrap; justify-content: flex-end; align-items: center; margin-left: auto;">
                  ${!isOutOfStock && item.price > 0 ? `
                    <button type="button" class="secondary-button" title="Fiyat %10 düşünce hedef alarm kur" style="padding: 5px 8px; font-size: 10.5px; height: auto; width: auto; border-radius: 7px; border-color: rgba(217,119,6,0.35); color: var(--amber-ink); background: rgba(245,158,11,0.08);" onclick="event.stopPropagation(); trackSearchResultWithTarget(this, ${index}, 10);">
                      🎯 -%10 Alarm
                    </button>
                  ` : ""}
                  ${(() => {
                    const ctx = window._negiysemContext;
                    if (!ctx) return "";
                    const qs = new URLSearchParams({
                      name: item.title || originalQuery || "Almadan Parçası",
                      cat: ctx.cat || "ust",
                      color: ctx.color || "siyah",
                      thickness: ctx.thickness || "orta",
                      ...(ctx.waterproof === "1" ? { waterproof: "1" } : {}),
                      ...(item.price ? { price: String(Math.round(item.price)) } : {}),
                    });
                    return `<a href="negiysem://add-item?${qs.toString()}"
                               class="secondary-button"
                               style="padding: 6px 10px; font-size: 11px; height: auto; width: auto; display: inline-flex; align-items: center; text-decoration: none; border-color: #5c4d3c; color: #5c4d3c;"
                               onclick="event.stopPropagation();">
                              ✨ Dolabıma Ekle
                            </a>`;
                  })()}
                  ${isFeatureEnabled("deal_share_card") && !isOutOfStock && item.price > 0 ? `
                    <button type="button" class="secondary-button" title="Instagram / WhatsApp Story PNG kartı oluştur" style="padding: 5px 8px; font-size: 10.5px; height: auto; width: auto; border-radius: 7px;" onclick="event.stopPropagation(); shareDealAsPngCard(${index});">
                      📸 Fırsatı Paylaş
                    </button>
                  ` : ""}
                  <button type="button" class="secondary-button" style="padding: 7px 11px; font-size: 11.5px; height: auto; width: auto; border-radius: 8px; border-color: rgba(40,122,80,0.35); color: var(--green-ink);" onclick="event.stopPropagation(); addSearchResultToCart(${index}, this);">
                    <i data-lucide="shopping-cart" style="width:12px; height:12px; margin-right:4px;"></i> + Sepet
                  </button>
                  ${storeLinkHtml}
                  ${buttonHtml}
                </div>
              </div>
            </div>
          `;
        }).join("")}
      </div>
      <div id="searchAlternativesBlock" class="hidden" style="margin:12px 0;padding:12px;border:1px solid var(--border);border-radius:10px;background:var(--surface);"></div>
      ${buildSmartDiscoveryExtensionHtml(originalQuery, response.category || "general")}
      <div class="dialog-actions" style="margin-top: 0;">
        <button class="secondary-button" type="button" onclick="closeDialog()" style="width: 100%;">Vazgeç</button>
      </div>
    </div>
  `;

  state.searchResults = products;

  if (!dialog.open) dialog.showModal();
  lucide.createIcons();
  if (window._almadanSelectedCard && window._almadanSelectedCard !== "none") {
    selectCardCampaign(window._almadanSelectedCard);
  }
  document.getElementById("searchSuggestDropdown")?.classList.add("hidden");
  // #103: Az sonuçlu, stoksuz veya pahalı aramalarda aynı kategoride en yakın 3 muadil ürünü getir
  if (isFeatureEnabled("product_alternatives") && (products.length < 4 || products.every(p => p.extra_info?.out_of_stock) || response.market_analysis?.verdict === "ALMA")) {
    loadSearchAlternatives(originalQuery, response.category || "general", cheapestPrice || null);
  }
}

window.voteProductOffer = async function(index, voteType, btnEl) {
  const item = (state.searchResults || [])[index];
  if (!item) return;
  const pkey = `${item.source || "store"}::${item.title || ""}`;
  if (btnEl) btnEl.disabled = true;
  try {
    const res = await api("/api/v1/products/vote", {
      method: "POST",
      body: JSON.stringify({ product_key: pkey, vote_type: voteType, title: item.title || "", source: item.source || "" }),
      timeoutMs: 10000,
    });
    const cnt = res?.counts?.[voteType] || 1;
    if (btnEl) {
      const base = btnEl.textContent.replace(/\s*\(\d+\)$/, "");
      btnEl.textContent = `${base} (${cnt})`;
    }
    showToast(res.duplicate ? "Bu ürün için oyun zaten kayıtlı." : "Geri bildirimin kaydedildi, teşekkürler!");
  } catch (e) {
    showToast(e.message || "Oylama kaydedilemedi.");
  } finally {
    if (btnEl) btnEl.disabled = false;
  }
};

async function loadSearchAlternatives(query, category, maxPrice) {
  const box = document.getElementById("searchAlternativesBlock");
  if (!box || !query) return;
  try {
    let url = `/api/v1/products/alternatives?query=${encodeURIComponent(query)}&category=${encodeURIComponent(category || "general")}&limit=3`;
    if (maxPrice && maxPrice > 0) url += `&max_price=${encodeURIComponent(maxPrice)}`;
    const res = await api(url, { timeoutMs: 8000 });
    const alts = res.alternatives || [];
    if (!alts.length) return;
    box.classList.remove("hidden");
    box.innerHTML = `
      <div style="font-size:12px;font-weight:800;color:var(--green-ink);margin-bottom:8px;">BENZER ALTERNATİFLER (${alts.length})</div>
      <div style="display:grid;grid-template-columns:repeat(auto-fit,minmax(180px,1fr));gap:8px;">
        ${alts.map(a => `
          <a href="${escapeHtml(a.url || "#")}" target="_blank" rel="sponsored nofollow noopener noreferrer" style="display:block;padding:10px;border:1px solid var(--border);border-radius:8px;text-decoration:none;color:var(--ink);">
            <div style="font-size:12px;font-weight:700;line-height:1.35;margin-bottom:4px;">${escapeHtml((a.title || "").slice(0, 72))}</div>
            <div style="font-size:13px;font-weight:800;color:var(--green-ink);">${currency.format(Number(a.price || 0))} · <span style="font-weight:600;color:var(--ink-2);">${escapeHtml(storeDisplayName(a.source || ""))}</span></div>
          </a>
        `).join("")}
      </div>`;
  } catch {}
}

window.addSearchResultToCart = function(index, btnEl) {
  const results = state.searchResults || [];
  const item = results[index];
  if (!item) return;

  const offers = {};
  results.forEach((p) => {
    const src = String(p.source || "").toLowerCase().trim();
    const pr = Number(p.price || 0);
    if (src && pr > 0 && (!offers[src] || pr < offers[src])) {
      offers[src] = pr;
    }
  });

  const itemName = item.title || window._lastSearchResponse?.query || "Ürün";
  const existingIdx = state.cart.findIndex(
    (c) => String(c.name || "").toLowerCase() === itemName.toLowerCase()
  );
  if (existingIdx >= 0) {
    const cur = state.cart[existingIdx];
    state.cart[existingIdx] = {
      ...cur,
      quantity: Math.min(99, (Number(cur.quantity) || 1) + 1),
      offers: Object.keys(offers).length ? { ...(cur.offers || {}), ...offers } : cur.offers,
      updated_at: new Date().toISOString(),
    };
    showToast(`Sepetteki miktar artırıldı: ${escapeHtml(itemName)}`);
  } else {
    state.cart.push({
      id: "cart-" + Date.now(),
      name: itemName,
      image_url: item.image_url || "",
      checked: false,
      quantity: 1,
      offers: Object.keys(offers).length ? offers : null,
      updated_at: new Date().toISOString(),
    });
    showToast(`Sepete eklendi: ${escapeHtml(itemName)} (${Object.keys(offers).length} mağaza fiyatıyla)`);
  }
  saveCartToLocalStorage();
  if (state.sharedListId) syncSharedListWithServer();
  if (state.activeView === "cart") renderCart();
  if (btnEl) {
    btnEl.innerHTML = "✓ Sepette";
    btnEl.style.background = "var(--green-bg, rgba(27,94,63,0.1))";
    btnEl.style.borderColor = "var(--green, #1b5e3f)";
    btnEl.style.color = "var(--green, #1b5e3f)";
  }
};

// Büyük/küçük harf ve I/İ/ı/i farkını yok sayan anahtar: "HUAWEI", "Huawei",
// "İPHONE" ve "iPhone" aynı anahtara düşer (marka çipleri + filtre eşleşmesi).
function foldTitleKey(text) {
  return String(text || "")
    .toLocaleLowerCase("tr-TR")
    .replace(/ı/g, "i")
    .replace(/i\u0307/g, "i");
}

function buildDynamicBrandFilterHtml(products, originalQuery) {
  if (!Array.isArray(products) || products.length < 2) return "";
  const stopWords = new Set(
    foldTitleKey(originalQuery)
      .split(/\s+/)
      .concat(["ve", "ile", "için", "icin", "ml", "gr", "kg", "lt", "l", "adet", "paket", "set", "1", "2", "3", "4", "5", "6"])
  );
  // Başlık başındaki durum/satış kelimeleri marka değildir ("Yenilenmiş
  // Apple iPhone 15" → Apple). Türkçe küçültme: "YENİLENMİŞ".toLowerCase()
  // noktalı "i̇" üretip aynı kelimeyi iki ayrı çip yapıyordu.
  const conditionWords = new Set(["yenilenmiş", "yenilenmis", "yeni", "ikinci", "el", "2.el", "outlet", "teşhir", "teshir", "orijinal", "orjinal", "sıfır", "sifir", "kutulu", "distribütör", "ithalatçı", "ithalatçi"]);
  const trLower = foldTitleKey;
  const tokenCounts = {};
  products.forEach((p) => {
    const words = String(p.title || "").trim().split(/\s+/)
      .map((w) => w.replace(/[^\wğüşıöçĞÜŞİÖÇ'-]/gi, ""))
      .filter(Boolean);
    let idx = 0;
    while (idx < words.length && conditionWords.has(trLower(words[idx]))) idx += 1;
    const firstWord = words[idx];
    if (!firstWord || firstWord.length < 2) return;
    const key = trLower(firstWord);
    if (stopWords.has(key)) return;
    if (!tokenCounts[key]) tokenCounts[key] = { label: firstWord, count: 0 };
    tokenCounts[key].count += 1;
  });
  const brands = Object.entries(tokenCounts)
    .filter(([, v]) => v.count >= 1)
    .sort((a, b) => b[1].count - a[1].count)
    .slice(0, 6);
  if (brands.length < 2) return "";

  return `
    <div id="dynamicBrandFilterBar" style="display:flex;align-items:center;gap:6px;flex-wrap:wrap;margin-bottom:12px;padding:8px 10px;border-radius:10px;background:var(--paper,#faf9f6);border:1px solid var(--border,#e6e4dd);">
      <span style="font-size:11px;font-weight:700;color:var(--ink-2);">Marka Filtresi:</span>
      <button type="button" class="brand-filter-chip active" data-brand="ALL" onclick="filterSearchResultsByBrand('ALL', this)"
        style="font-size:11px;font-weight:700;padding:4px 10px;border-radius:999px;border:1px solid #141715;background:#141715;color:#fff;cursor:pointer;">
        Tümü (${products.length})
      </button>
      ${brands.map(([key, info]) => `
        <button type="button" class="brand-filter-chip" data-brand="${escapeHtml(key)}" onclick="filterSearchResultsByBrand('${escapeHtml(key)}', this)"
          style="font-size:11px;font-weight:600;padding:4px 10px;border-radius:999px;border:1px solid var(--border,#e6e4dd);background:var(--surface,#fff);color:var(--ink);cursor:pointer;">
          ${escapeHtml(info.label)} (${info.count})
        </button>
      `).join("")}
    </div>
  `;
}

window.filterSearchResultsByBrand = function(brandKey, btnEl) {
  document.querySelectorAll(".brand-filter-chip").forEach((b) => {
    const active = b === btnEl;
    b.style.background = active ? "#141715" : "var(--surface, #fff)";
    b.style.color = active ? "#fff" : "var(--ink)";
    b.style.borderColor = active ? "#141715" : "var(--border,#e6e4dd)";
  });
  window._resultFilters = { ...(window._resultFilters || {}), brand: brandKey };
  applyResultFilters();
};

// Marka ve garanti filtreleri birlikte uygulanır (biri diğerini ezmesin).
function applyResultFilters() {
  const f = window._resultFilters || {};
  const brandKey = f.brand || "ALL";
  document.querySelectorAll("#searchResultsCardsList .search-result-card").forEach((card) => {
    const titleLower = card.getAttribute("data-title-lower") || "";
    const brandOk = brandKey === "ALL" || titleLower.includes(brandKey);
    const warrantyOk = !f.officialOnly || card.getAttribute("data-warranty") === "official";
    card.style.display = brandOk && warrantyOk ? "flex" : "none";
  });
}

function buildWarrantyFilterHtml(products) {
  window._resultFilters = { brand: "ALL", officialOnly: false };
  const list = Array.isArray(products) ? products : [];
  const official = list.filter((p) => p.extra_info?.warranty === "official").length;
  if (!official || official === list.length) return "";
  return `
    <label style="display:inline-flex;align-items:center;gap:6px;margin:0 0 12px;font-size:12px;font-weight:600;color:var(--ink-2);cursor:pointer;">
      <input type="checkbox" onchange="window._resultFilters={...(window._resultFilters||{}),officialOnly:this.checked};applyResultFilters();">
      Sadece resmi garantili (${official})
    </label>`;
}
window.applyResultFilters = applyResultFilters;

window.selectCardCampaign = function(cardId) {
  window._almadanSelectedCard = cardId || "none";
  const campaigns = window._almadanCardCampaigns || [];
  const camp = campaigns.find(c => c.id === cardId) || { id: "none", rate: 0, cap: 0 };

  document.querySelectorAll(".card-campaign-pill").forEach(btn => {
    const active = btn.getAttribute("data-card-id") === camp.id;
    btn.style.background = active ? "#287a50" : "var(--surface, #fff)";
    btn.style.color = active ? "#fff" : "var(--ink)";
    btn.style.borderColor = active ? "#287a50" : "var(--line)";
  });

  document.querySelectorAll(".net-card-price-badge").forEach(el => {
    const raw = parseFloat(el.getAttribute("data-raw-price") || "0");
    if (!raw || camp.rate <= 0) {
      el.style.display = "none";
      el.textContent = "";
      return;
    }
    const benefit = Math.min(camp.cap || 9999, raw * camp.rate);
    const netPrice = Math.max(0, raw - benefit);
    el.textContent = `Net: ${currency.format(netPrice)}`;
    el.style.display = "inline-block";
  });
};

window.trackSearchResultWithTarget = async function(button, index, dropPct) {
  const item = state.searchResults ? state.searchResults[index] : null;
  if (!item || !item.price) return;
  const targetPrice = Math.max(1, Math.round(item.price * (1 - dropPct / 100)));
  const extra = { ...(item.extra_info || {}), target_price: targetPrice };
  button.disabled = true;
  button.textContent = "Kuruluyor…";
  try {
    await api("/products", {
      method: "POST",
      body: JSON.stringify({
        title: item.title,
        url: item.url,
        price: item.price,
        source: item.source,
        image_url: item.image_url,
        original_price: item.original_price,
        extra_info: extra,
      }),
    });
    showToast(`🎯 Hedef alarm kuruldu: ${currency.format(targetPrice)} altına düşünce haber vereceğiz!`);
    await loadProducts();
    button.textContent = "✓ Alarm Aktif";
  } catch (error) {
    if (isLoginRequiredError(error)) {
      promptLoginForTracking("Hedef fiyat alarmı kurmak için giriş yapmalısın.");
    } else {
      showToast(error.message || "Alarm kurulamadı.");
    }
    button.disabled = false;
    button.textContent = `🎯 -%${dropPct} Alarm`;
  }
};

function buildSmartDiscoveryExtensionHtml(query, category) {
  const q = String(query || "").toLowerCase();
  const isFashion = category === "fashion" || /\b(trençkot|trenckot|ceket|mont|kaban|pantolon|jean|ayakkabı|sneaker|bot|elbise|tişört|tisort|gömlek|kazak|çanta)\b/i.test(q);

  if (isFashion) {
    const comboSuggestions = q.includes("ayakkabı") || q.includes("sneaker")
      ? ["Bej Trençkot", "Keten Pantolon", "Oversize Beyaz Gömlek"]
      : ["Beyaz Deri Sneaker", "Siyah Boğazlı Kazak", "Deri Omuz Çantası"];
    return `
      <div style="margin-bottom:14px; padding:12px 14px; border-radius:10px; background:rgba(92,77,60,0.06); border:1px solid rgba(92,77,60,0.2);">
        <div style="font-size:11.5px; font-weight:800; color:#5c4d3c; margin-bottom:6px;">👗 NE GİYSEM KOMBİN TAMAMLAYICI ÖNERİLERİ</div>
        <p style="font-size:12px; color:var(--ink-2); margin:0 0 8px;">Bu parçayla uyumlu eksik parçaları tek tıkla kıyaslayıp dolabına ekleyebilirsin:</p>
        <div style="display:flex; gap:6px; flex-wrap:wrap;">
          ${comboSuggestions.map(s => `
            <button type="button" class="secondary-button" style="font-size:11px; padding:5px 10px; height:auto; border-radius:999px;" onclick="closeDialog(); runTextProductSearch(${inlineJsArg(s)});">
              ✨ ${escapeHtml(s)}
            </button>
          `).join("")}
        </div>
      </div>
    `;
  }

  let muadilTitle = "Fiyat / Performans Alternatifi Ara";
  let muadilQuery = "";
  if (q.includes("dyson")) { muadilTitle = "Dyson'a göre %45 daha ekonomik muadil önerisi:"; muadilQuery = "Philips Marathon Ultimate Süpürge"; }
  else if (q.includes("airpods")) { muadilTitle = "AirPods'a göre daha ekonomik ANC kulaklık muadili:"; muadilQuery = "Anker Soundcore Liberty 4 NC"; }
  else if (q.includes("la roche") || q.includes("güneş kremi")) { muadilTitle = "Aynı koruma faktöründe fiyat/performans muadili:"; muadilQuery = "Garnier Ambre Solaire Güneş Kremi SPF 50"; }
  else if (q.includes("airfryer") || q.includes("philips")) { muadilTitle = "Daha uygun fiyatlı XXL Airfryer muadili:"; muadilQuery = "Xiaomi Mi Smart Air Fryer"; }
  else if (q.includes("stanley")) { muadilTitle = "Benzer yalıtımlı ekonomik termos muadili:"; muadilQuery = "Thermos Paslanmaz Çelik Termos 1 L"; }
  else if (q.includes("iphone")) { muadilTitle = "Benzer kamera/performans segmenti alternatifi:"; muadilQuery = "Samsung Galaxy S24 128 GB"; }

  if (!muadilQuery) return "";
  return `
    <div style="margin-bottom:14px; padding:11px 14px; border-radius:10px; background:rgba(40,122,80,0.05); border:1px dashed rgba(40,122,80,0.3); display:flex; align-items:center; justify-content:space-between; gap:10px; flex-wrap:wrap;">
      <div style="font-size:12px; color:var(--ink);">
        <strong style="color:var(--green-ink);">💡 ${escapeHtml(muadilTitle)}</strong>
        <span style="display:block; font-size:11.5px; color:var(--ink-2); margin-top:2px;">${escapeHtml(muadilQuery)}</span>
      </div>
      <button type="button" class="secondary-button" style="font-size:11.5px; padding:6px 12px; height:auto; border-radius:8px; white-space:nowrap;" onclick="closeDialog(); runTextProductSearch(${inlineJsArg(muadilQuery)});">
        Muadili Kıyasla →
      </button>
    </div>
  `;
}

window.triggerSuggestionSearch = function(query) {
  const input = document.getElementById("productUrl");
  if (input) {
    input.value = query;
  }
  const dd = document.getElementById("searchSuggestDropdown");
  if (dd) dd.classList.add("hidden");
  runTextProductSearch(query);
};

window.applySearchSortAndFilter = function(storeFilter, sortMode) {
  if (!window._lastSearchResponse) return;
  window._lastSearchResponse._storeFilter = storeFilter;
  window._lastSearchResponse._sortMode = sortMode;
  showSearchResults(window._lastSearchResponse);
};

(function initSearchAutocomplete() {
  let debounceTimer = null;
  document.addEventListener("input", (e) => {
    if (!e.target || e.target.id !== "productUrl") return;
    const dd = document.getElementById("searchSuggestDropdown");
    if (!dd) return;
    const val = e.target.value.trim();
    clearTimeout(debounceTimer);
    if (val.length < 2 || val.startsWith("http://") || val.startsWith("https://") || val.startsWith("www.")) {
      dd.classList.add("hidden");
      dd.innerHTML = "";
      return;
    }
    debounceTimer = setTimeout(async () => {
      try {
        const res = await fetch(`/api/search/suggest?q=${encodeURIComponent(val)}&limit=7`);
        if (!res.ok) return;
        const data = await res.json();
        const items = data.suggestions || [];
        if (!items.length || document.getElementById("productUrl")?.value.trim() !== val) {
          dd.classList.add("hidden");
          return;
        }
        dd.innerHTML = items.map(item => `
          <button type="button" onmousedown="event.preventDefault(); triggerSuggestionSearch(${inlineJsArg(item)})"
            style="width:100%;display:flex;align-items:center;justify-content:space-between;gap:8px;padding:10px 14px;background:transparent;border:none;border-bottom:1px solid var(--border,#e6e4dd);color:var(--ink,#141715);font-size:13px;font-weight:600;cursor:pointer;text-align:left;"
            onmouseover="this.style.background='var(--green-bg, rgba(27,94,63,0.08))'" onmouseout="this.style.background='transparent'">
            <span>${escapeHtml(item)}</span>
            <span style="font-size:11.5px;color:var(--green,#1b5e3f);font-weight:700;">Fiyatları Gör →</span>
          </button>
        `).join("");
        dd.classList.remove("hidden");
      } catch {
        dd.classList.add("hidden");
      }
    }, 200);
  });

  document.addEventListener("focusout", (e) => {
    if (e.target && e.target.id === "productUrl") {
      setTimeout(() => {
        document.getElementById("searchSuggestDropdown")?.classList.add("hidden");
      }, 150);
    }
  });

  document.addEventListener("click", (e) => {
    const dd = document.getElementById("searchSuggestDropdown");
    if (dd && !e.target.closest("#urlForm")) {
      dd.classList.add("hidden");
    }
  });
})();


async function reportWrongMatch(index, kind = "match") {
  const item = state.searchResults ? state.searchResults[index] : null;
  if (!item) return;
  try {
    await api("/api/feedback/wrong-match", {
      method: "POST",
      body: JSON.stringify({
        kind,
        shown_price: Number(item.price) || null,
        query: window._lastSearchQuery || "",
        product_title: item.title || "",
        product_source: item.source || "",
        product_url: item.url || "",
      }),
    });
    showToast(kind === "price"
      ? "Teşekkürler! Bu fiyatı mağazadan tekrar kontrol edeceğiz."
      : "Bildirdiğin için teşekkürler, eşleşmeyi inceleyeceğiz.");
  } catch (e) {
    showToast("Geri bildirim gönderilemedi, lütfen tekrar dene.");
  }
}
window.reportWrongMatch = reportWrongMatch;

async function trackSearchResultProduct(button, index) {
  const item = state.searchResults ? state.searchResults[index] : null;
  if (!item) return;
  addToRecentlyViewed(item);

  button.disabled = true;
  button.innerHTML = `<span class="spinner"></span> Ekleniyor`;

  let title = item.title;
  let price = item.price;
  let originalPrice = item.original_price;

  const sizeSelect = document.getElementById("fashionSizeSelect");
  if (sizeSelect && sizeSelect.value) {
    title = `${item.title} (${sizeSelect.value})`;
  }

  try {
    await api("/products", {
      method: "POST",
      body: JSON.stringify({
        title: title,
        url: item.url,
        price: price,
        source: item.source,
        image_url: item.image_url,
        original_price: originalPrice,
        extra_info: item.extra_info || {}
      }),
    });

    showToast("Ürün radara eklendi.");
    closeDialog();
    document.getElementById("productUrl").value = "";
    await loadProducts();
    switchView("tracking");
  } catch (error) {
    if (isLoginRequiredError(error)) {
      promptLoginForTracking("Bir ürünü fiyat radarına eklemek için hesap açman gerekiyor.");
    } else {
      showToast(`Ürün kaydedilemedi: ${escapeHtml(error.message)}`);
    }
    button.disabled = false;
    button.innerHTML = `<i data-lucide="radar" style="width:12px; height:12px; margin-right:4px;"></i> Radara Ekle`;
    lucide.createIcons();
  }
}

function showParsedProduct(parsed) {
  state.parsedProduct = parsed;
  const dialog = document.getElementById("productDialog");
  const content = document.getElementById("dialogContent");
  const title = parsed.title || "Ürün bilgisi tamamlanamadı";

  const isSupplement = parsed.source === "supplementler" ||
                       parsed.source === "proteinocean" ||
                       (parsed.extra_info && parsed.extra_info.category === "supplement");

  const isCosmetics = parsed.source === "gratis" ||
                      parsed.source === "rossmann" ||
                      (parsed.extra_info && parsed.extra_info.category === "cosmetics");

  content.innerHTML = `
    <div class="dialog-product-image">
      ${parsed.image_url
        ? `<img src="${escapeHtml(proxiedImageUrl(parsed.image_url))}" alt="${escapeHtml(title)}" loading="lazy"
            onerror="imageFallback(this, '${getStoreIcon(parsed.source, title)}')">`
        : `<span class="product-placeholder"><i data-lucide="${getStoreIcon(parsed.source, title)}"></i></span>`}
    </div>
    <div class="dialog-body">
      <p class="source-name">${escapeHtml(storeDisplayName(parsed.source))}</p>
      <h2>${escapeHtml(title)}</h2>
      <div class="decision-panel">
        <div class="score-ring">${parsed.confidence}</div>
        <div>
          <strong>Bilgi güveni</strong>
          <p>${parsed.price ? "Ürün ve fiyat bilgisi bulundu." : "Fiyat bulunamadı. Aşağıdan elle tamamlayabilirsin."}</p>
        </div>
      </div>
      ${parsed.deal_message ? `
      <div class="decision-panel" style="background:${parsed.deal_verdict === 'al' ? 'rgba(40,122,80,.08)' : 'rgba(255,152,0,.08)'}; border:1px solid ${parsed.deal_verdict === 'al' ? 'rgba(40,122,80,.25)' : 'rgba(255,152,0,.25)'};">
        <span style="font-size:22px;">${parsed.deal_verdict === 'al' ? '✅' : parsed.deal_verdict === 'bekle' ? '⏳' : '📊'}</span>
        <div>
          <strong>Bu fiyata değer mi?</strong>
          <p>${escapeHtml(parsed.deal_message)}</p>
        </div>
      </div>` : ""}
      <div class="manual-fields">
        <label class="manual-field">
          <span>Ürün adı</span>
          <input id="parsedTitle" type="text" value="${escapeHtml(parsed.title || "")}" placeholder="Ürün adını yaz">
        </label>
        <label class="manual-field">
          <span>Güncel fiyat</span>
          <input id="parsedPrice" type="text" inputmode="decimal" value="${parsed.price ?? ""}" placeholder="Örn. 1849,90">
        </label>
        <label class="manual-field">
          <div style="display:flex; justify-content:space-between; align-items:center; width:100%;">
            <span>Hedef Fiyat Eşiği (Alarm)</span>
            <label style="display:flex; align-items:center; gap:4px; cursor:pointer; margin:0;">
              <input type="checkbox" id="parsedStockAlarm" style="width:14px;height:14px;accent-color:var(--green);">
              <span style="font-size:10.5px; color:var(--ink-2); font-weight:700; text-transform:uppercase;">Stok Takibi</span>
            </label>
          </div>
          <input id="parsedTargetPrice" type="text" inputmode="decimal" placeholder="Bu fiyata düşünce haber ver (İsteğe bağlı)">
        </label>
        <details style="margin: 4px 0;">
          <summary style="cursor:pointer; font-size:12.5px; font-weight:700; color:var(--ink-2); padding:4px 0;">Gelişmiş seçenekler (stok hatırlatıcı)</summary>
          <label class="manual-field">
            <span>Son Satın Alma Tarihi</span>
            <input id="parsedLastPurchasedDate" type="date">
          </label>
          <label class="manual-field">
            <span>Tekrar Alma Periyodu (Gün)</span>
            <input id="parsedRestockPeriod" type="number" min="1" max="730" placeholder="Örn. 30">
          </label>
        </details>
        ${isSupplement ? `
        <label class="manual-field">
          <span>Toplam Servis Sayısı</span>
          <input id="parsedServings" type="number" value="${parsed.extra_info && parsed.extra_info.servings ? parsed.extra_info.servings : ""}" placeholder="Örn. 60">
        </label>
        <div id="parsedServingPriceRow" class="form-hint" style="margin-top: -6px; color: var(--green-ink); font-weight: 700; min-height: 16px;"></div>
        ` : ""}
        ${isCosmetics ? `
        <label class="manual-field">
          <span>Kozmetik Açılış Tarihi</span>
          <input id="parsedOpeningDate" type="date" value="" placeholder="Açılış Tarihi">
        </label>
        <label class="manual-field">
          <span>Kullanım Ömrü (Ay)</span>
          <input id="parsedShelfLife" type="number" value="12" placeholder="Örn. 12">
        </label>
        ` : ""}
        <p class="form-hint">Otomatik bulunan bilgileri kontrol edip düzeltebilirsin.</p>
      </div>
      ${parsed.warnings.length ? `<p class="source-name">${parsed.warnings.map(escapeHtml).join(" ")}</p>` : ""}

      <!-- Fiyat Geçmişi Grafiği -->
      <div id="parsedPriceHistoryChartContainer" class="hidden" style="margin-top: 16px; margin-bottom: 16px; padding: 12px; background: #fbfcf9; border: 1px solid var(--line); border-radius: 6px;">
        <p id="parsedPriceHistoryEmptyState" class="hidden" style="font-size: 12px; color: var(--muted); margin: 0; padding: 8px 0; text-align: center;">Bu ürün için henüz fiyat geçmişi kaydı yok. Fiyat değişimleri izlendikçe burada görünecek.</p>
        <div id="parsedPriceHistoryChartInner">
          <p class="source-name" style="margin-top: 0; margin-bottom: 8px; font-weight: 600; color: var(--ink);">Fiyat Değişim Grafiği (Son 90 Gün)</p>
          <p id="priceHistoryLowestInfo" style="font-size:12px; color:var(--green-ink); font-weight:700; margin:0 0 8px;"></p>
          <div style="position: relative; height: 160px; width: 100%;">
            <canvas id="parsedPriceHistoryChart"></canvas>
          </div>
        </div>
      </div>

      <div id="alternativeSellersContainer" style="margin-top: 16px; margin-bottom: 16px; padding: 16px; border-radius: 8px; background: rgba(255,255,255,0.02); border: 1px solid var(--line);">
        <p id="altSellersStatusText" style="font-size: 11px; font-weight: 700; color: var(--ink-2); text-transform: uppercase; letter-spacing: 0.5px; margin: 0 0 12px; transition: opacity .25s ease;">Alternatif satıcılar aranıyor...</p>
        <div style="display:flex; flex-direction:column; gap:8px;">
          <div class="skeleton-row" style="height:36px; border-radius:6px;"></div>
          <div class="skeleton-row" style="height:36px; border-radius:6px; animation-delay: 0.2s;"></div>
          <div class="skeleton-row" style="height:36px; border-radius:6px; animation-delay: 0.4s;"></div>
        </div>
      </div>
      <p class="dialog-error" id="trackProductError" hidden></p>
      <div class="dialog-actions" style="display:flex; flex-direction:column; gap:8px;">
        ${parsed.canonical_url ? `
        <a class="primary-button" style="width:100%; text-decoration:none; display:inline-flex; align-items:center; justify-content:center; gap:8px;" href="${escapeHtml(parsed.canonical_url)}" target="_blank" rel="sponsored nofollow noopener noreferrer" onclick="trackStoreVisit(state.parsedProduct)">
          <i data-lucide="external-link" style="width:16px;height:16px;"></i>
          Mağazaya Git
        </a>
        ` : ""}
        <div style="display:flex; gap:8px; width:100%;">
          <button class="secondary-button" style="flex:1;" type="button" onclick="closeDialog()">Vazgeç</button>
          <button class="${parsed.canonical_url ? 'secondary-button' : 'primary-button'}" style="flex:1;" type="button" id="trackParsedButton" onclick="trackParsedProduct()">
            <i data-lucide="radar"></i>
            Takibe al
          </button>
        </div>
        <button class="secondary-button" style="width:100%; border-color:#25D366; color:#25D366; display:inline-flex; align-items:center; justify-content:center; gap:8px;" type="button" onclick="shareProductWhatsApp(state.parsedProduct)">
          <i data-lucide="share-2" style="width:16px;height:16px;color:#25D366;"></i>
          WhatsApp ile Paylaş
        </button>
      </div>
    </div>
  `;

  dialog.showModal();
  document.getElementById("parsedTitle").addEventListener("input", updateTrackButton);
  document.getElementById("parsedPrice").addEventListener("input", updateTrackButton);

  const updateServingPrice = () => {
    const servingsInput = document.getElementById("parsedServings");
    const priceInput = document.getElementById("parsedPrice");
    const display = document.getElementById("parsedServingPriceRow");
    if (!servingsInput || !priceInput || !display) return;

    const price = parseUserPrice(priceInput.value);
    const servings = parseInt(servingsInput.value, 10);

    if (price && servings && servings > 0) {
      const perServing = price / servings;
      display.textContent = `Servis başına maliyet: ${currency.format(perServing)}`;
    } else {
      display.textContent = "";
    }
  };

  if (isSupplement) {
    document.getElementById("parsedServings").addEventListener("input", updateServingPrice);
    document.getElementById("parsedPrice").addEventListener("input", updateServingPrice);
    updateServingPrice();
  }

  updateTrackButton();
  findAlternativeSellers(parsed);
  renderPriceHistoryChart(parsed.source + '::' + title);
  lucide.createIcons();
}

async function findAlternativeSellers(parsed) {
  const container = document.getElementById("alternativeSellersContainer");
  if (!container) return;

  // Bekleme boyunca kullanıcıyı oyalayan, gerçekte olan işi yansıtan
  // dönen durum metni (mağaza taraması -> AI doğrulama -> son adım).
  const statusPhases = [
    "Mağazalar taranıyor…",
    "Fiyatlar karşılaştırılıyor…",
    "Doğru ürün eşleştiriliyor (AI)…",
    "Neredeyse hazır…",
  ];
  let phaseIndex = 0;
  const statusEl = document.getElementById("altSellersStatusText");
  const statusTimer = statusEl ? setInterval(() => {
    phaseIndex = (phaseIndex + 1) % statusPhases.length;
    statusEl.style.opacity = "0";
    setTimeout(() => {
      if (!statusEl.isConnected) return;
      statusEl.textContent = statusPhases[phaseIndex];
      statusEl.style.opacity = "1";
    }, 250);
  }, 1400) : null;

  try {
    const data = await api("/api/find-alternatives", {
      method: "POST",
      body: JSON.stringify({ title: parsed.title, original_url: parsed.canonical_url, source: parsed.source, image_url: parsed.image_url, price: parsed.price || null })
    });
    const alts = data.alternatives || [];

    if (alts.length === 0) {
      const links = data.search_links || [];
      if (links.length) {
        container.innerHTML = `
          <p style="font-size:12px; color:#a0aab0; margin:0 0 8px; text-align:center;">Otomatik eşleşme bulunamadı — bu mağazalarda arayabilirsin:</p>
          <div style="display:flex; flex-wrap:wrap; gap:6px; justify-content:center;">
            ${links.map(l => `<a href="${escapeHtml(l.url)}" target="_blank" rel="nofollow noopener noreferrer" style="font-size:12px; padding:6px 10px; border:1px solid var(--border); border-radius:8px; text-decoration:none; color:var(--ink); font-weight:600;">🔎 ${escapeHtml(l.label)}</a>`).join("")}
          </div>`;
      } else {
        container.innerHTML = `<p style="font-size:12px; color:#a0aab0; margin:0; text-align:center;">Alternatif satıcı bulunamadı.</p>`;
      }
      return;
    }

    let fakeDiscountWarning = "";
    if (parsed.original_price && parsed.price) {
      const prices = alts.map(a => a.price).filter(p => p > 0);
      if (prices.length > 0) {
        const avgPrice = prices.reduce((a, b) => a + b, 0) / prices.length;
        if (parsed.original_price > avgPrice * 1.15) {
          fakeDiscountWarning = `
            <div style="margin-bottom: 12px; padding: 10px; border-radius: 6px; background: rgba(255, 60, 60, 0.1); border: 1px solid rgba(255, 60, 60, 0.3); color: #ff6b6b; font-size: 13px;">
              <strong style="display:flex; align-items:center; gap:4px;"><i data-lucide="alert-triangle" style="width:14px;height:14px;"></i> Sahte İndirim Tespit Edildi!</strong>
              <div style="margin-top:4px; opacity:0.9;">Mağaza ürünün ${currency.format(parsed.original_price)} değerinden düştüğünü iddia ediyor, ancak piyasa ortalaması zaten ${currency.format(avgPrice)} seviyesinde.</div>
            </div>
          `;
        }
      }
    }

    const validPrices2 = alts.map(a => a.price).filter(p => p > 0);
    const minPrice2 = validPrices2.length > 0 ? Math.min(...validPrices2) : -1;
    const maxPrice2 = validPrices2.length > 0 ? Math.max(...validPrices2) : -1;

    const urlAnalysisHtml = data.market_analysis ? renderMarketAnalysisBanner(data.market_analysis) : "";

    let html = urlAnalysisHtml + fakeDiscountWarning + `
      <div style="font-size:11px;font-weight:700;color:var(--ink-2);margin-bottom:8px;letter-spacing:.5px;text-transform:uppercase;">
        ${alts.length} Mağaza Karşılaştırması ${maxPrice2 > minPrice2 + 1 ? `· <span style="color:var(--green-ink);">${currency.format((maxPrice2-minPrice2))} tasarruf mümkün</span>` : ""}
      </div>
      <div style="display:flex;flex-direction:column;gap:7px;">`;

    alts.forEach((a) => {
      const altJson = escapeHtml(JSON.stringify(a));
      const brand = getStoreBrand(a.source);
      const isCheapest = minPrice2 > 0 && a.price === minPrice2;
      const savingVsMax = a.price > 0 && maxPrice2 > a.price ? (maxPrice2 - a.price) : 0;

      let badges = [];
      if (isCheapest) badges.push(`<span style="background:#287a50;color:#fff;padding:2px 6px;border-radius:3px;font-size:9px;font-weight:800;">EN UCUZ</span>`);
      if (a.labels?.includes("Sponsorlu")) badges.push(`<span style="background:rgba(255,183,77,.15);color:#ffb74d;border:1px solid rgba(255,183,77,.3);padding:2px 6px;border-radius:3px;font-size:9px;font-weight:700;">Reklam</span>`);
      if (["amazon","hepsiburada"].includes(String(a.source).toLowerCase())) badges.push(`<span style="background:rgba(171,71,188,.1);color:#ab47bc;border:1px solid rgba(171,71,188,.25);padding:2px 6px;border-radius:3px;font-size:9px;font-weight:700;">🛡 Güvenilir</span>`);
      const fastDeliverySources = ["migros","carrefoursa","sokmarket","metro","file","a101"];
      if (fastDeliverySources.includes(String(a.source).toLowerCase())) badges.push(`<span style="background:rgba(41,182,246,.1);color:#29b6f6;border:1px solid rgba(41,182,246,.25);padding:2px 6px;border-radius:3px;font-size:9px;font-weight:700;">⚡ Hızlı</span>`);

      const badgesHtml = badges.length > 0 ? `<div style="display:flex;gap:3px;flex-wrap:wrap;margin-top:3px;">${badges.join("")}</div>` : "";

      let finalPrice = `${currency.format(a.price)}`;
      let oldPriceDisplay = a.original_price && a.original_price > a.price ? `<span style="font-size:10px;color:var(--ink-2);text-decoration:line-through;margin-left:4px;">${currency.format(a.original_price)}</span>` : "";

      html += `
        <div class="alt-seller-card" onclick="selectAlternativeSeller(this)" data-alt='${altJson}'
          style="display:flex;justify-content:space-between;align-items:center;background:${isCheapest ? 'rgba(40,122,80,0.06)' : 'var(--bg-card,#fff)'};padding:9px 11px;border-radius:8px;cursor:pointer;border:${isCheapest ? '1.5px solid #287a5055' : '1px solid var(--line)'};transition:.15s;"
          onmouseover="this.style.borderColor='${brand.color}55';this.style.background='${brand.bg}';"
          onmouseout="this.style.borderColor='${isCheapest ? '#287a5055' : 'var(--line)'}';this.style.background='${isCheapest ? 'rgba(40,122,80,0.06)' : 'var(--bg-card,#fff)'}';">
          <div style="display:flex;align-items:center;gap:9px;min-width:0;flex:1;">
            ${storeLogoHtml(a.source, 32)}
            <div style="min-width:0;">
              <div style="font-size:13px;font-weight:800;color:${brand.color};">${escapeHtml(brand.name)}</div>
              <div style="font-size:10.5px;color:var(--ink-2);white-space:nowrap;overflow:hidden;text-overflow:ellipsis;max-width:160px;">${escapeHtml(a.title)}</div>
              ${badgesHtml}
            </div>
          </div>
          <div style="font-weight:800;color:var(--green-dark);text-align:right;flex-shrink:0;display:flex;flex-direction:column;align-items:flex-end;">
            <span style="font-size:15px;">${finalPrice}${oldPriceDisplay}</span>
            ${savingVsMax > 1 ? `<span style="font-size:10px;color:var(--green-ink);font-weight:700;">−₺${savingVsMax.toFixed(0)}</span>` : ""}
          </div>
        </div>
      `;
    });
    html += `</div>`;

    container.innerHTML = html;
    lucide.createIcons();
  } catch (err) {
    container.innerHTML = `<p style="font-size:12px; color:#ff6b6b; margin:0; text-align:center;">Alternatifler aranırken hata oluştu.</p>`;
  } finally {
    if (statusTimer) clearInterval(statusTimer);
  }
}

window.selectAlternativeSeller = function(el) {
  document.querySelectorAll('.alt-seller-card').forEach(c => {
    c.style.border = '1px solid var(--line)';
    c.style.background = 'var(--bg-card,#fff)';
  });
  el.style.border = '1.5px solid #287a50';
  el.style.background = 'rgba(40,122,80,0.08)';

  const alt = JSON.parse(el.getAttribute('data-alt'));

  const parsedPrice = document.getElementById("parsedPrice");
  const parsedTitle = document.getElementById("parsedTitle");
  if (parsedPrice) {
    parsedPrice.value = String(alt.price).replace('.', ',');
    parsedPrice.dispatchEvent(new Event('input'));
  }
  if (parsedTitle) {
    parsedTitle.value = alt.title;
    parsedTitle.dispatchEvent(new Event('input'));
  }

  const sourceNameEl = document.querySelector(".dialog-body .source-name");
  if (sourceNameEl) sourceNameEl.innerText = storeDisplayName(alt.source);

  if (state.parsedProduct) {
     state.parsedProduct.canonical_url = addAffiliateTag(alt.url || alt.canonical_url || state.parsedProduct.canonical_url, alt.source);
     state.parsedProduct.source = alt.source;
     if (alt.image_url) state.parsedProduct.image_url = alt.image_url;
     state.parsedProduct.title = alt.title;
     state.parsedProduct.price = alt.price;
     state.parsedProduct.original_price = alt.original_price;

     const imgEl = document.querySelector(".dialog-product-image");
     if (imgEl && state.parsedProduct.image_url) {
       imgEl.innerHTML = `<img src="${escapeHtml(state.parsedProduct.image_url)}" alt="${escapeHtml(state.parsedProduct.title)}" style="max-height:100%;">`;
     }
  }
};

function parseUserPrice(value) {
  let text = String(value || "").trim().replace(/[^\d,.]/g, "");
  if (!text) return null;

  if (text.includes(",") && text.includes(".")) {
    text = text.lastIndexOf(",") > text.lastIndexOf(".")
      ? text.replaceAll(".", "").replace(",", ".")
      : text.replaceAll(",", "");
  } else if (text.includes(",")) {
    text = text.replaceAll(".", "").replace(",", ".");
  } else {
    const parts = text.split(".");
    if (parts.length === 2 && parts[1].length === 3) text = parts.join("");
  }

  const price = Number(text);
  return Number.isFinite(price) && price > 0 ? price : null;
}

function updateTrackButton() {
  const button = document.getElementById("trackParsedButton");
  if (!button) return;

  const title = document.getElementById("parsedTitle").value.trim();
  const price = parseUserPrice(document.getElementById("parsedPrice").value);
  button.disabled = !title || !price;
}

async function trackParsedProduct() {
  const parsed = state.parsedProduct;
  if (!parsed) return;

  const button = document.getElementById("trackParsedButton");
  const errorBox = document.getElementById("trackProductError");
  const title = document.getElementById("parsedTitle").value.trim();
  const price = parseUserPrice(document.getElementById("parsedPrice").value);

  const targetPriceInput = document.getElementById("parsedTargetPrice");
  const targetPrice = targetPriceInput ? parseUserPrice(targetPriceInput.value) : null;
  const lastPurchasedDate = document.getElementById("parsedLastPurchasedDate")?.value || "";
  const restockPeriod = Number(document.getElementById("parsedRestockPeriod")?.value || 0);

  const servingsInput = document.getElementById("parsedServings");
  const servings = servingsInput ? parseInt(servingsInput.value, 10) : null;

  if (!title || !price) {
    showDialogError("Ürün adı ve geçerli fiyat gerekli.");
    return;
  }

  button.disabled = true;
  button.innerHTML = `<span class="spinner"></span> Kaydediliyor`;
  errorBox.hidden = true;

  const extraInfo = { ...(parsed.extra_info || {}) };
  if (targetPrice) {
    extraInfo.target_price = targetPrice;
  }
  if (lastPurchasedDate && Number.isFinite(restockPeriod) && restockPeriod > 0) {
    extraInfo.last_purchased_date = lastPurchasedDate;
    extraInfo.restock_period_days = restockPeriod;
  }
  if (servings && !isNaN(servings)) {
    extraInfo.servings = servings;
  }

  const openingDateInput = document.getElementById("parsedOpeningDate");
  const openingDate = openingDateInput ? openingDateInput.value.trim() : null;
  const shelfLifeInput = document.getElementById("parsedShelfLife");
  const shelfLife = shelfLifeInput ? parseInt(shelfLifeInput.value, 10) : null;

  if (openingDate) {
    extraInfo.opening_date = openingDate;
  }
  if (shelfLife && !isNaN(shelfLife)) {
    extraInfo.shelf_life_months = shelfLife;
  }

  try {
    await api("/products", {
      method: "POST",
      body: JSON.stringify({
        title,
        url: parsed.canonical_url,
        price,
        source: parsed.source,
        image_url: parsed.image_url,
        original_price: parsed.original_price,
        extra_info: extraInfo,
      }),
    });

    closeDialog();
    document.getElementById("productUrl").value = "";
    showToast("Ürün fiyat radarına eklendi.");
    await loadProducts();
    switchView("tracking");

    // Misafir kullanıcılar için tarayıcı bildirimi (Web Push) açma daveti
    if (!state.auth.user && Notification.permission !== "granted" && Notification.permission !== "denied") {
      setTimeout(() => {
        if (confirm("Takip ettiğin ürünün fiyatı düştüğünde tarayıcı bildirimi almak ister misin?")) {
          enablePushNotifications();
        }
      }, 800);
    }
  } catch (error) {
    if (isLoginRequiredError(error)) {
      closeDialog();
      promptLoginForTracking("Bir ürünü fiyat radarına eklemek için hesap açman gerekiyor.");
    } else {
      showDialogError(`Ürün kaydedilemedi: ${error.message}`);
    }
    button.disabled = false;
    button.innerHTML = `<i data-lucide="radar"></i> Takibe al`;
    lucide.createIcons();
  }
}

function showDialogError(message) {
  const errorBox = document.getElementById("trackProductError");
  if (!errorBox) {
    showToast(message);
    return;
  }

  errorBox.textContent = message;
  errorBox.hidden = false;
  errorBox.scrollIntoView({ behavior: "smooth", block: "nearest" });
}

function openProduct(id) {
  const product = state.products.find((item) => item.id === id);
  if (!product) return;

  const dialog = document.getElementById("productDialog");
  const content = document.getElementById("dialogContent");
  const history = product.price_history.map((item) => item.price);
  const lowest = Math.min(...history);
  const highest = Math.max(...history);

  // Fiyat geçmişini kronolojik sıraya göre diz
  const sortedHistory = [...product.price_history].sort((a, b) => new Date(a.seen_at) - new Date(b.seen_at));
  const labels = sortedHistory.map((item) => {
    if (!item.seen_at) return "İlk Kayıt";
    return new Intl.DateTimeFormat("tr-TR", {
      day: "2-digit",
      month: "short",
    }).format(new Date(item.seen_at));
  });
  const prices = sortedHistory.map((item) => item.price);

  const extraInfo = product.extra_info || {};
  let assistantHtml = "";

  // 1. Supplement porsiyon ve servis maliyeti
  if (extraInfo.servings) {
    const servings = parseInt(extraInfo.servings, 10);
    const costPerServing = product.current_price / servings;
    assistantHtml += `
      <div class="assistant-info-box">
        <div class="assistant-info-title">
          <i data-lucide="dumbbell"></i> Porsiyon Analizi
        </div>
        <div class="assistant-info-content">
          Bu ürün <strong>${servings} servis</strong> içeriyor.<br>
          Servis başına maliyet: <strong>${currency.format(costPerServing)}</strong>
        </div>
      </div>
    `;
  }

  // 2. PC donanım uyumluluk bilgileri
  if (extraInfo.compatibility_info) {
    assistantHtml += `
      <div class="assistant-info-box">
        <div class="assistant-info-title">
          <i data-lucide="cpu"></i> Donanım Uyumluluk Rehberi
        </div>
        <div class="assistant-info-content">
          ${escapeHtml(extraInfo.compatibility_info)}
        </div>
      </div>
    `;
  }

  // 2.5. Kozmetik son kullanma ve ömür bilgisi
  if (extraInfo.opening_date && extraInfo.shelf_life_months) {
    const openingDate = new Date(extraInfo.opening_date);
    const shelfMonths = parseInt(extraInfo.shelf_life_months, 10);
    const expDate = new Date(openingDate.getTime() + shelfMonths * 30 * 24 * 60 * 60 * 1000);
    const now = new Date();
    const daysLeft = Math.ceil((expDate - now) / (1000 * 60 * 60 * 24));

    let statusMsg = "";
    if (daysLeft < 0) {
      statusMsg = `<span style="color: var(--red); font-weight: 700;">Kullanım ömrü dolmuş! (${Math.abs(daysLeft)} gün önce)</span>`;
    } else {
      statusMsg = `Kalan kullanım süresi: <strong>${daysLeft} gün</strong>`;
    }

    assistantHtml += `
      <div class="assistant-info-box">
        <div class="assistant-info-title">
          <i data-lucide="calendar"></i> Kozmetik Ömür Takibi
        </div>
        <div class="assistant-info-content">
          Açılış Tarihi: <strong>${extraInfo.opening_date}</strong> (Kullanım Ömrü: <strong>${shelfMonths} Ay</strong>)<br>
          Son Kullanma Hedefi: <strong>${expDate.toISOString().split('T')[0]}</strong><br>
          ${statusMsg}
        </div>
      </div>
    `;
  }

  if (extraInfo.last_purchased_date && extraInfo.restock_period_days) {
    const purchasedAt = new Date(extraInfo.last_purchased_date);
    const dueAt = new Date(
      purchasedAt.getTime()
      + Number(extraInfo.restock_period_days) * 24 * 60 * 60 * 1000,
    );
    const daysUntilDue = Math.ceil((dueAt - new Date()) / (24 * 60 * 60 * 1000));
    const restockStatus = daysUntilDue > 0
      ? `${daysUntilDue} gün sonra yeniden alma zamanı`
      : `${Math.abs(daysUntilDue)} gündür yeniden alma zamanı gelmiş`;

    assistantHtml += `
      <div class="assistant-info-box">
        <div class="assistant-info-title">
          <i data-lucide="repeat-2"></i> Periyodik İhtiyaç Asistanı
        </div>
        <div class="assistant-info-content">
          ${Number(extraInfo.restock_period_days)} günlük periyot takip ediliyor.<br>
          Sonraki hedef: <strong>${dueAt.toLocaleDateString("tr-TR")}</strong><br>
          <strong>${restockStatus}</strong>
        </div>
      </div>
    `;
  }

  // 3. Hedef fiyat alarm bilgisi
  if (extraInfo.target_price) {
    assistantHtml += `
      <div class="assistant-info-box">
        <div class="assistant-info-title">
          <i data-lucide="bell-ring"></i> Hedef Fiyat Alarmı
        </div>
        <div class="assistant-info-content">
          Hedef fiyatın: <strong>${currency.format(extraInfo.target_price)}</strong>. Fiyat bu seviyeye veya altına düştüğünde bildirim gönderilecektir.
        </div>
      </div>
    `;
  }

  // 4. Sahte İndirim Analiz Raporu
  const forecast = product.discount_forecast;
  if (forecast) {
    assistantHtml += `
      <div class="forecast-panel ${forecast.status === "ready" ? "" : "forecast-pending"}">
        <div class="forecast-heading">
          <div>
            <span class="forecast-label">7 GÜNLÜK TAHMİN</span>
            <strong>${forecast.status === "ready"
              ? `%${forecast.probability} indirim ihtimali`
              : "Tahmin hazırlanıyor"}</strong>
          </div>
          <span class="forecast-recommendation">${escapeHtml(forecast.recommendation)}</span>
        </div>
        <p>${escapeHtml(forecast.message)}</p>
        ${forecast.status === "ready" ? `
          <div class="forecast-stats">
            <span>Güven <strong>${escapeHtml(forecast.confidence)}</strong></span>
            <span>Beklenen düşüş <strong>%${forecast.expected_drop_percent}</strong></span>
            <span>Veri <strong>${forecast.observation_count} kayıt</strong></span>
          </div>
        ` : ""}
      </div>
    `;
  }

  const discountAnalysis = product.discount_analysis;
  if (discountAnalysis) {
    const badgeColor = discountAnalysis.badge_color || "gray";
    const statusText = discountAnalysis.status || "normal";
    assistantHtml += `
      <div class="discount-analysis-panel badge-${badgeColor}">
        <span class="analysis-status-badge bg-${badgeColor}">${escapeHtml(statusText)}</span>
        <div class="assistant-info-content" style="font-weight: 500;">
          ${escapeHtml(discountAnalysis.message)}
        </div>
      </div>
    `;
  }

  // 5. Diğer Mağaza Fiyat Karşılaştırması
  const comparison = product.price_comparison || [];
  let comparisonHtml = "";
  if (comparison.length > 0) {
    comparisonHtml += `
      <div class="price-chart-container" style="margin: 18px 0; padding: 12px; background: #f4f6f2; border: 1px solid var(--line); border-radius: 8px;">
        <p class="source-name" style="margin-top: 0; margin-bottom: 10px; font-weight: 700; color: var(--green-dark); display: flex; align-items: center; justify-content: space-between;">
          <span style="display: flex; align-items: center; gap: 6px;"><i data-lucide="arrow-left-right" style="width: 14px; height: 14px;"></i> Diğer Mağazalardaki Fiyatlar</span>
          <button onclick="refreshProductComparison('${product.id}')" style="background: none; border: none; color: var(--green-ink); font-size: 11px; font-weight: 700; cursor: pointer; padding: 0; display: flex; align-items: center; gap: 4px;">
            <i data-lucide="refresh-cw" style="width: 11px; height: 11px;"></i> Yenile
          </button>
        </p>
        <div style="display: flex; flex-direction: column; gap: 8px;">
          ${comparison.map((item, idx) => {
            const isCheapest = idx === 0 && item.price < product.current_price;
            const borderStyle = isCheapest ? "border: 1px solid var(--green); background: var(--green-bg);" : "border: 1px solid var(--line); background: var(--surface);";
            const badgeStyle = isCheapest ? "background: var(--green); color: white; padding: 2px 4px; border-radius: 4px; font-size: 9px; font-weight: 800; margin-left: 4px;" : "";
            return `
            <div style="display: flex; align-items: center; justify-content: space-between; padding: 8px 10px; border-radius: 6px; ${borderStyle}">
              <div style="display: flex; align-items: center; gap: 8px; min-width: 0; flex: 1; margin-right: 10px;">
                <span style="font-size: 11px; font-weight: 800; text-transform: uppercase; color: var(--muted); min-width: 75px; display: inline-block;">${escapeHtml(item.store)}</span>
                <span style="font-size: 12px; font-weight: 500; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; color: var(--ink);">${escapeHtml(item.title)}</span>
              </div>
              <div style="display: flex; align-items: center; gap: 10px; flex-shrink: 0;">
                <strong style="color: ${isCheapest ? "var(--green-dark)" : "var(--ink)"}; font-size: 13px;">${currency.format(item.price)}</strong>
                ${isCheapest ? `<span style="${badgeStyle}">EN UCUZ</span>` : ""}
          <a href="${escapeHtml(safeHttpUrl(addAffiliateTag(item.url, item.store)))}" target="_blank" rel="noopener noreferrer" style="color: var(--muted); display: inline-grid; place-items: center; width: 26px; height: 26px; border: 1px solid var(--line); border-radius: 4px; background: white;" title="Mağazaya git">
                  <i data-lucide="external-link" style="width: 14px; height: 14px; color: var(--ink);"></i>
                </a>
              </div>
            </div>
            `;
          }).join("")}
        </div>
      </div>
    `;
  } else {
    comparisonHtml += `
      <div class="price-chart-container" style="margin: 18px 0; padding: 12px; background: #fbfcf9; border: 1px solid var(--line); border-radius: 6px; text-align: center;">
        <button class="card-button" style="margin-top: 0; width: auto; display: inline-flex; align-items: center; gap: 6px; padding: 8px 16px;" onclick="refreshProductComparison('${product.id}')">
          <i data-lucide="search" style="width: 14px; height: 14px;"></i>
          Diğer Mağazalardaki Fiyatları Sorgula
        </button>
      </div>
    `;
  }

  content.innerHTML = `
    <div class="dialog-product-image">${productImage(product)}</div>
    <div class="dialog-body">
      <p class="source-name">${escapeHtml(storeDisplayName(product.source))}</p>
      <h2>${escapeHtml(product.title)}</h2>
      <div class="decision-panel">
        <div class="score-ring">${product.deal_score}</div>
        <div>
          <strong>${escapeHtml(product.verdict.toUpperCase())}</strong>
          <p>${escapeHtml(product.reason)}</p>
        </div>
      </div>

      <!-- Akıllı Asistan Bilgileri -->
      ${assistantHtml}

      <div class="price-row">
        <span class="price">${currency.format(product.current_price)}</span>
        <span class="verdict">${escapeHtml(product.verdict)}</span>
      </div>
      <p class="source-name">En düşük ${currency.format(lowest)} · En yüksek ${currency.format(highest)}</p>

      <!-- Fiyat Geçmişi Grafiği -->
      <div class="price-chart-container" style="margin: 18px 0; padding: 12px; background: #fbfcf9; border: 1px solid var(--line); border-radius: 6px;">
        <p class="source-name" style="margin-top: 0; margin-bottom: 8px; font-weight: 600; color: var(--ink);">Fiyat Değişim Grafiği</p>
        ${sortedHistory.length === 0
          ? `<p style="font-size: 12px; color: var(--muted); margin: 0; padding: 12px 0; text-align: center;">Bu ürün için henüz fiyat geçmişi kaydı yok. Fiyat değişimleri izlendikçe burada görünecek.</p>`
          : `<div style="position: relative; height: 160px; width: 100%;">
          <canvas id="priceHistoryChart"></canvas>
        </div>`}
      </div>

      <!-- Fiyat Karşılaştırması -->
      ${comparisonHtml}

      <div class="manual-fields">
        <label class="manual-field">
          <span>Yeni fiyat kaydı</span>
          <input id="newPriceInput" type="text" inputmode="decimal" placeholder="Örn. 1749,90">
        </label>
        <button class="secondary-button" onclick="updateProductPrice('${product.id}')">Fiyatı güncelle</button>
      </div>

      <!-- Tüketim & Bitme Takibi -->
      <div class="manual-fields" style="margin-top: 14px; border-top: 1px solid var(--line); padding-top: 14px;">
        <label style="display: flex; align-items: center; gap: 8px; cursor: pointer; font-size: 13px; font-weight: 700; color: var(--ink); margin-bottom: 10px;">
          <input type="checkbox" id="enableRestockTracking" style="accent-color: var(--green); width: 16px; height: 16px;" ${extraInfo.restock_period_days ? "checked" : ""} onchange="document.getElementById('restockFields').style.display = this.checked ? 'block' : 'none'">
          Tüketim & Bitme Takibi Aktif
        </label>
        <div id="restockFields" style="display: ${extraInfo.restock_period_days ? "block" : "none"}; margin-bottom: 10px;">
          <div style="display: flex; gap: 10px; margin-bottom: 10px;">
            <label class="manual-field" style="flex: 1; margin: 0;">
              <span style="font-size: 11px;">Tüketim Süresi (Gün)</span>
              <input id="restockPeriodInput" type="number" min="1" value="${extraInfo.restock_period_days || 30}" style="padding: 6px 10px; font-size: 12px;">
            </label>
            <label class="manual-field" style="flex: 1; margin: 0;">
              <span style="font-size: 11px;">Son Satın Alım</span>
              <input id="restockLastPurchasedInput" type="date" value="${extraInfo.last_purchased_date || new Date().toISOString().split('T')[0]}" style="padding: 6px 10px; font-size: 12px;">
            </label>
          </div>
        </div>
        <button class="secondary-button" style="width: 100%; font-size: 12px; height: 34px;" onclick="window.saveRestockTracking('${product.id}')">Takip Ayarlarını Kaydet</button>
      </div>
      <div class="dialog-actions">
        <button class="secondary-button" style="flex:1;" type="button" onclick="showToast('Koleksiyonlar özelliği çok yakında aktif olacak!')">
          <i data-lucide="bookmark-plus"></i>
          Listeye Ekle
        </button>
        <button class="danger-button" style="flex:1;" type="button" onclick="removeTrackedProduct('${product.id}')">
          <i data-lucide="trash-2"></i>
          Takipten çıkar
        </button>
        <button class="primary-button" style="flex:1;" onclick="window.open(${inlineJsArg(safeHttpUrl(addAffiliateTag(product.url, product.source)))}, '_blank', 'noopener,noreferrer')">
          <i data-lucide="external-link"></i>
          Mağazaya git
        </button>
      </div>
      <button class="card-button" onclick="refreshSingleProduct('${product.id}')">
        <i data-lucide="refresh-cw"></i>
        Şimdi otomatik kontrol et
      </button>
      <button class="card-button" onclick="shareProduct('${product.id}')">
        <i data-lucide="share-2"></i>
        Bu fırsatı paylaş
      </button>
      <button class="card-button" onclick="shareProductWhatsApp(state.products.find(p => p.id === '${product.id}'))" style="border-color:#25D366; color:#25D366; display:inline-flex; align-items:center; justify-content:center; gap:8px; margin-top:8px;">
        <i data-lucide="share-2" style="width:16px;height:16px;color:#25D366;"></i>
        WhatsApp ile Paylaş
      </button>

      <!-- Topluluk İncelemeleri -->
      <div class="manual-fields" style="margin-top: 14px; border-top: 1px solid var(--line); padding-top: 14px;">
        <h3 style="font-size: 14px; margin-bottom: 8px; color: var(--ink); display:flex; align-items:center; gap:6px;">
          <i data-lucide="message-square" style="width:16px;height:16px;"></i> Topluluk İncelemeleri
        </h3>
        <div id="reviewsList" style="display:flex; flex-direction:column; gap:8px; margin-bottom: 12px; max-height: 200px; overflow-y: auto;">
           <div class="loading-row" style="margin:0;"><span class="spinner" style="width:14px;height:14px;border-width:2px;border-color:#a0aab0;border-top-color:transparent;"></span><span style="font-size:12px;color:#a0aab0;">Yorumlar yükleniyor...</span></div>
        </div>
        <div style="display:flex; gap:8px; align-items:center;">
           <input type="text" id="reviewComment" placeholder="Bu fiyat/satıcı hakkında ne düşünüyorsun?" style="flex:1; padding: 8px; font-size:12px; border-radius:6px; background:var(--bg-lighter); border:1px solid var(--line); color:var(--ink);">
           <select id="reviewRating" style="padding: 8px; font-size:12px; border-radius:6px; background:var(--bg-lighter); border:1px solid var(--line); color:var(--ink); width:auto;">
              <option value="5">⭐⭐⭐⭐⭐</option>
              <option value="4">⭐⭐⭐⭐</option>
              <option value="3">⭐⭐⭐</option>
              <option value="2">⭐⭐</option>
              <option value="1">⭐</option>
           </select>
           <button class="primary-button" style="padding: 8px 12px;" onclick="submitProductReview('${product.id}')">Gönder</button>
        </div>
      </div>
    </div>
  `;

  dialog.showModal();
  lucide.createIcons();

  loadProductReviews(product.id);

  // Grafik çizimi
  setTimeout(async () => {
    const ctx = document.getElementById("priceHistoryChart");
    if (!ctx) return;
    await ensureChartJs();

    const existingChart = Chart.getChart(ctx);
    if (existingChart) {
      existingChart.destroy();
    }

    new Chart(ctx, {
      type: "line",
      data: {
        labels: labels,
        datasets: [
          {
            label: "Fiyat",
            data: prices,
            borderColor: "#287a50", // --green
            backgroundColor: "rgba(40, 122, 80, 0.08)",
            borderWidth: 2,
            tension: 0.15,
            pointBackgroundColor: "#287a50",
            pointBorderColor: "#ffffff",
            pointBorderWidth: 1.5,
            pointRadius: 4.5,
            pointHoverRadius: 6.5,
            fill: true,
          },
        ],
      },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        plugins: {
          legend: { display: false },
          tooltip: {
            mode: "index",
            intersect: false,
            callbacks: {
              label: function (context) {
                return currency.format(context.raw);
              },
            },
          },
        },
        scales: {
          x: {
            grid: { display: false },
            ticks: {
              font: { family: "DM Sans", size: 10 },
              color: "#687068",
            },
          },
          y: {
            grid: { color: "#dfe3dc" },
            ticks: {
              font: { family: "DM Sans", size: 10 },
              color: "#687068",
              callback: function (value) {
                return "₺" + value;
              },
            },
          },
        },
      },
    });
  }, 100);
}

window.loadProductReviews = async function(productId) {
  const list = document.getElementById("reviewsList");
  if (!list) return;
  try {
    const res = await fetch(`/api/products/${productId}/reviews`);
    const data = await res.json();
    if (!data.reviews || data.reviews.length === 0) {
      list.innerHTML = `<div style="font-size:12px; color:#a0aab0; text-align:center; padding: 10px;">Henüz yorum yapılmamış. İlk değerlendiren sen ol!</div>`;
      return;
    }
    list.innerHTML = data.reviews.map(r => `
      <div style="background: rgba(255,255,255,0.03); border: 1px solid var(--line); border-radius: 6px; padding: 8px 10px;">
         <div style="display:flex; justify-content:space-between; align-items:center; margin-bottom: 4px;">
            <span style="font-weight:700; font-size:11px; color:#e8ede8;">${escapeHtml(r.user_name)}</span>
            <span style="font-size:10px;">${"⭐".repeat(r.rating)}</span>
         </div>
         <div style="font-size:12px; color:#a0aab0;">${escapeHtml(r.comment)}</div>
      </div>
    `).join("");
  } catch (err) {
    list.innerHTML = `<div style="font-size:12px; color:#ff6b6b; text-align:center;">Yorumlar yüklenemedi.</div>`;
  }
};

window.submitProductReview = async function(productId) {
  const commentInput = document.getElementById("reviewComment");
  const ratingInput = document.getElementById("reviewRating");
  if (!commentInput || !ratingInput) return;

  const comment = commentInput.value.trim();
  if (!comment) return showToast("Lütfen bir yorum yaz.");

  try {
    await api(`/api/products/${productId}/reviews`, {
      method: "POST",
      body: JSON.stringify({ rating: parseInt(ratingInput.value, 10) || 5, comment: comment })
    });
    commentInput.value = "";
    showToast("Yorumun eklendi!");
    loadProductReviews(productId);
  } catch (e) {
    showToast(e.message || "Yorum eklenirken hata oluştu.");
  }
};

async function updateProductPrice(productId) {
  const input = document.getElementById("newPriceInput");
  const price = parseUserPrice(input?.value);

  if (!price) {
    showToast("Geçerli bir fiyat yaz.");
    return;
  }

  try {
    const updated = await api(`/products/${productId}/prices`, {
      method: "POST",
      body: JSON.stringify({ price }),
    });

    state.products = state.products.map((product) => (
      product.id === productId ? updated : product
    ));
    renderAll();
    showToast("Yeni fiyat kaydedildi, fırsat skoru güncellendi.");
    openProduct(productId);
  } catch (error) {
    showToast(error.message);
  }
}

async function removeTrackedProduct(productId) {
  const product = state.products.find((item) => item.id === productId);
  if (!product) return;

  const confirmed = window.confirm(`"${product.title}" takipten çıkarılsın mı?`);
  if (!confirmed) return;

  try {
    await api(`/products/${productId}`, { method: "DELETE" });
    state.products = state.products.filter((item) => item.id !== productId);
    closeDialog();
    renderAll();
    showToast("Ürün takip listesinden çıkarıldı.");
  } catch (error) {
    showToast(error.message);
  }
}

async function shareProduct(productId) {
  const product = state.products.find((item) => item.id === productId);
  if (!product) return;

  const price = currency.format(product.current_price);
  const storeName = escapeHtml(product.source ? storeDisplayName(product.source) : "mağaza");
  const text = `${product.title} — ${storeName}'da ${price}! Almadan ile karşılaştır:`;
  const baseUrl = product.url || window.location.href;
  const sep = baseUrl.includes("?") ? "&" : "?";

  if (navigator.share) {
    try {
      const url = `${baseUrl}${sep}utm_source=native_share&utm_medium=share`;
      trackShareUtm("native_share", "share", "web_share_api");
      await navigator.share({ title: product.title, text, url });
      return;
    } catch (e) {
      if (e.name === "AbortError") return; // kullanıcı paylaşımı iptal etti
      // diğer tüm hatalarda WhatsApp fallback'ine düş
    }
  }

  const url = `${baseUrl}${sep}utm_source=whatsapp&utm_medium=share`;
  const waText = encodeURIComponent(`${text} ${url}`);
  trackShareUtm("whatsapp", "share", "whatsapp");
  window.open(`https://wa.me/?text=${waText}`, "_blank", "noopener,noreferrer");
}

async function refreshSingleProduct(productId) {
  showToast("Ürünün güncel fiyatı kontrol ediliyor…");

  try {
    const result = await api(`/products/${productId}/refresh`, {
      method: "POST",
    });

    state.products = state.products.map((product) => (
      product.id === productId ? result.product : product
    ));
    renderAll();
    openProduct(productId);

    if (result.status === "success" && result.price_changed) {
      showToast(`Fiyat güncellendi: ${currency.format(result.new_price)}`);
    } else if (result.status === "success") {
      showToast("Fiyat değişmemiş.");
    } else {
      showToast(`Fiyat bulunamadı: ${escapeHtml(result.message)}`);
    }
  } catch (error) {
    showToast(error.message);
  }
}

async function refreshAllPrices() {
  const button = document.getElementById("refreshButton");
  button.disabled = true;
  button.innerHTML = `<span class="spinner"></span> Kontrol ediliyor`;

  try {
    const result = await api("/refresh-all", { method: "POST" });
    await loadProducts();
    showToast(`${result.successful} ürün kontrol edildi, ${result.failed} üründe fiyat bulunamadı.`);
  } catch (error) {
    showToast(error.message);
  } finally {
    button.disabled = false;
    button.innerHTML = `<i data-lucide="scan-line"></i> Fiyatları kontrol et`;
    lucide.createIcons();
  }
}

async function showNotifications() {
  try {
    // İki ayrı bildirim kaynağı var: /notifications = cihaz bazlı fiyat
    // alarmı/katalog eşleşmesi, /api/notifications = hesap bazlı mağaza
    // takibi/kampanya bildirimi (girişsizken 403 döner, sorun değil).
    // Zil ikonu ikisini de tek listede göstermeli -- aksi halde mağaza
    // takip onayı hiçbir yerde görünmez.
    const [notifications, pushConfig, storeNotifResult] = await Promise.all([
      api("/notifications"),
      api("/push/config"),
      api("/api/notifications").catch(() => ({ notifications: [] })),
    ]);
    const dialog = document.getElementById("productDialog");
    const content = document.getElementById("dialogContent");
    const pushState = await currentPushState(pushConfig);

    const storeNotifications = (storeNotifResult.notifications || []).map(item => ({
      type: "store_follow",
      title: item.title,
      message: item.body,
      created_at: item.created_at,
      url: item.url,
    }));
    const merged = [...notifications, ...storeNotifications]
      .sort((a, b) => new Date(b.created_at) - new Date(a.created_at));

    content.innerHTML = `
      <div class="dialog-body">
        <p class="eyebrow">BİLDİRİMLER</p>
        <h2>Fırsat hareketleri</h2>
        <div class="push-settings">
          <div>
            <strong>Fiyat alarmı bildirimleri</strong>
            <span>${escapeHtml(pushState.message)}</span>
          </div>
          ${pushState.action === "enable"
            ? `<button class="primary-button compact-button" type="button" onclick="enablePushNotifications()">Aç</button>`
            : pushState.action === "disable"
              ? `<button class="secondary-button compact-button" type="button" onclick="disablePushNotifications()">Kapat</button>`
              : ""}
        </div>
        <div class="notification-list">
          ${merged.length
            ? merged.map((item) => {
                let badgeHtml = "";
                if (item.type === "catalog_bim") {
                  badgeHtml = `<span class="analysis-status-badge bg-blue" style="font-size: 9px; padding: 2px 4px; border-radius: 3px; font-weight: 700; margin-right: 6px;">BİM AKTÜEL</span>`;
                } else if (item.type === "catalog_a101") {
                  badgeHtml = `<span class="analysis-status-badge bg-yellow" style="font-size: 9px; padding: 2px 4px; border-radius: 3px; font-weight: 700; color: #775815; margin-right: 6px;">A101 AKTÜEL</span>`;
                } else if (item.type === "catalog_gratis") {
                  badgeHtml = `<span class="analysis-status-badge bg-red" style="font-size: 9px; padding: 2px 4px; border-radius: 3px; font-weight: 700; margin-right: 6px;">GRATİS</span>`;
                } else if (item.type === "stock_back") {
                  badgeHtml = `<span class="analysis-status-badge bg-green" style="font-size: 9px; padding: 2px 4px; border-radius: 3px; font-weight: 700; margin-right: 6px;">STOK GELDİ</span>`;
                } else if (item.type === "catalog_match") {
                  badgeHtml = `<span class="analysis-status-badge bg-green" style="font-size: 9px; padding: 2px 4px; border-radius: 3px; font-weight: 700; margin-right: 6px;">KATALOĞA DÜŞTÜ!</span>`;
                } else if (item.type === "store_follow") {
                  badgeHtml = `<span class="analysis-status-badge bg-blue" style="font-size: 9px; padding: 2px 4px; border-radius: 3px; font-weight: 700; margin-right: 6px;">MAĞAZA</span>`;
                }

                return `
                  <div class="notification-item">
                    <div style="display: flex; align-items: center; margin-bottom: 4px;">
                      ${badgeHtml}
                      <strong>${escapeHtml(item.title)}</strong>
                    </div>
                    <span>${escapeHtml(item.message)}</span>
                    <time>${formatDate(item.created_at)}</time>
                  </div>
                `;
              }).join("")
            : `<div class="empty-state">Henüz fiyat düşüşü bildirimi yok.</div>`}
        </div>
      </div>
    `;
    dialog.showModal();
    await api("/notifications/read-all", { method: "POST" });
    if (storeNotifications.length) {
      api("/api/notifications/read-all", { method: "POST" }).catch(() => {});
    }
  } catch (error) {
    showToast(error.message);
  }
}

async function registerServiceWorker() {
  if (!("serviceWorker" in navigator)) return null;
  try {
    // Kök yoldan kayıt: /static/sw.js'in kapsamı yalnızca /static/ idi, ana
    // sayfayı (/) offline sunamıyordu ve 7 gün önbellekte kalıyordu.
    // /sw.js no-cache ile servis ediliyor (app/main.py).
    const regs = await navigator.serviceWorker.getRegistrations();
    const legacy = regs.filter((r) => (r.scope || "").endsWith("/static/"));
    const legacySubs = [];
    for (const r of legacy) {
      const sub = await r.pushManager?.getSubscription().catch(() => null);
      if (sub) legacySubs.push(sub.toJSON());
      await r.unregister().catch(() => false);
    }
    const registration = await navigator.serviceWorker.register("/sw.js", { scope: "/" });
    if (legacySubs.length && "Notification" in window && Notification.permission === "granted") {
      migrateLegacyPushSubscriptions(legacySubs).catch((err) => console.debug("Push aboneliği taşınamadı:", err));
    }
    return registration;
  } catch (err) {
    console.debug("Service worker kaydı başarısız:", err);
    return null;
  }
}

// Eski /static/ kapsamlı SW'deki push aboneliğini yeni kök kayda taşır;
// aksi halde bildirim açmış kullanıcılar sessizce bildirim almayı keserdi.
async function migrateLegacyPushSubscriptions(legacySubs) {
  const config = await api("/push/config");
  if (!config?.enabled || !config.public_key) return;
  const registration = await navigator.serviceWorker.ready;
  let subscription = await registration.pushManager.getSubscription();
  if (!subscription) {
    subscription = await registration.pushManager.subscribe({
      userVisibleOnly: true,
      applicationServerKey: urlBase64ToUint8Array(config.public_key),
    });
  }
  await api("/push/subscriptions", { method: "POST", body: JSON.stringify(subscription.toJSON()) });
  for (const old of legacySubs) {
    if (old.endpoint && old.endpoint !== subscription.endpoint) {
      await api("/push/subscriptions", { method: "DELETE", body: JSON.stringify(old) }).catch(() => null);
    }
  }
}

async function currentPushState(config) {
  if (!config.enabled) {
    return {
      action: null,
      message: "Sunucuda web bildirimleri henüz etkin değil.",
    };
  }
  if (!("serviceWorker" in navigator) || !("PushManager" in window) || !("Notification" in window)) {
    return {
      action: null,
      message: "Bu tarayıcı web bildirimlerini desteklemiyor.",
    };
  }
  if (Notification.permission === "denied") {
    return {
      action: null,
      message: "Bildirim izni tarayıcı ayarlarından engellenmiş.",
    };
  }

  const registration = await navigator.serviceWorker.ready;
  const subscription = await registration.pushManager.getSubscription();
  return subscription
    ? { action: "disable", message: "Bu cihazda bildirimler açık." }
    : { action: "enable", message: "Hedef fiyat ve ciddi düşüşlerde haber al." };
}

function urlBase64ToUint8Array(value) {
  const padding = "=".repeat((4 - (value.length % 4)) % 4);
  const base64 = (value + padding).replaceAll("-", "+").replaceAll("_", "/");
  const raw = atob(base64);
  return Uint8Array.from([...raw].map((character) => character.charCodeAt(0)));
}

async function enablePushNotifications() {
  try {
    const config = await api("/push/config");
    if (!config.enabled || !config.public_key) {
      throw new Error("Web bildirimleri sunucuda henüz etkinleştirilmedi.");
    }

    const permission = await Notification.requestPermission();
    if (permission !== "granted") {
      throw new Error("Bildirim izni verilmedi.");
    }

    const registration = await navigator.serviceWorker.ready;
    let subscription = await registration.pushManager.getSubscription();
    if (!subscription) {
      subscription = await registration.pushManager.subscribe({
        userVisibleOnly: true,
        applicationServerKey: urlBase64ToUint8Array(config.public_key),
      });
    }

    await api("/push/subscriptions", {
      method: "POST",
      body: JSON.stringify(subscription.toJSON()),
    });
    closeDialog();
    showToast("Fiyat alarmı bildirimleri açıldı.");
  } catch (error) {
    showToast(error.message);
  }
}

async function disablePushNotifications() {
  try {
    const registration = await navigator.serviceWorker.ready;
    const subscription = await registration.pushManager.getSubscription();
    if (subscription) {
      await api("/push/subscriptions", {
        method: "DELETE",
        body: JSON.stringify(subscription.toJSON()),
      });
      await subscription.unsubscribe();
    }
    closeDialog();
    showToast("Bu cihazdaki bildirimler kapatıldı.");
  } catch (error) {
    showToast(error.message);
  }
}

function checkStatusText(product) {
  if (product.last_check_status === "success") {
    return `Son kontrol: ${formatDate(product.last_checked_at)}`;
  }
  if (product.last_check_status === "failed") {
    return "Otomatik fiyat bulunamadı";
  }
  return "İlk otomatik kontrol bekleniyor";
}

function formatDate(value) {
  if (!value) return "Henüz kontrol edilmedi";
  return new Intl.DateTimeFormat("tr-TR", {
    day: "2-digit",
    month: "short",
    hour: "2-digit",
    minute: "2-digit",
  }).format(new Date(value));
}

function productImage(product) {
  if (product.image_url) {
    return `<img src="${escapeHtml(proxiedImageUrl(product.image_url))}" alt="${escapeHtml(product.title)}"
      loading="lazy" onerror="imageFallback(this, '${getStoreIcon(product.source, product.title)}')">`;
  }
  const icon = getStoreIcon(product.source, product.title);
  return `<span class="product-placeholder"><i data-lucide="${icon}"></i></span>`;
}

async function switchView(view, opts = {}) {
  if (view !== "discover") {
    await ensureAppViewsMounted();
  }
  state.activeView = view;
  const sections = {
    discover:  document.getElementById("discoverView"),
    tracking:  document.getElementById("trackingView"),
    savings:   document.getElementById("savingsView"),
    bulletins: document.getElementById("bulletinsView"),
    cart:      document.getElementById("cartView"),
  };

  Object.entries(sections).forEach(([name, section]) => {
    if (section) section.classList.toggle("hidden", name !== view);
  });

  const introBand = document.querySelector(".intro-band");
  if (introBand) introBand.style.display = (view === "discover") ? "" : "none";

  document.querySelectorAll("[data-view]").forEach((button) => {
    button.classList.toggle("active", button.dataset.view === view);
  });

  if (opts.pushHistory !== false) {
    const targetPath = _VIEW_TO_PATH[view];
    if (targetPath && window.location.pathname !== targetPath && !(view === "discover" && window.location.pathname === "/ara")) {
      try { window.history.pushState({ view }, "", targetPath); } catch {}
    }
  }

  if (view === "cart") {
    renderCart();
  }
  if (view === "savings") {
    loadReceipts(document.getElementById("receiptMonthFilter")?.value || "");
    renderSavingsCharts();
    renderReceiptCharts();
  }
  if (view === "bulletins") {
    loadStores();
  }

  window.scrollTo({ top: 0, behavior: "smooth" });

  // Rehber popup — ilk ziyarette göster
  setTimeout(() => showGuide(view), 150);
}
window.switchView = switchView;

async function pasteUrl() {
  try {
    const value = await navigator.clipboard.readText();
    document.getElementById("productUrl").value = value;
  } catch {
    showToast("Pano izni verilmedi. Linki elle yapıştırabilirsin.");
  }
}

async function refreshProductComparison(productId) {
  showToast("Diğer mağazalardaki fiyatlar sorgulanıyor…");
  try {
    const updated = await api(`/products/${productId}/compare`, {
      method: "POST",
    });

    state.products = state.products.map((product) => (
      product.id === productId ? updated : product
    ));
    renderAll();
    openProduct(productId);
    showToast("Diğer mağaza fiyatları güncellendi.");
  } catch (error) {
    showToast(error.message);
  }
}

function closeDialog() {
  const dialog = document.getElementById("productDialog");
  if (dialog.open) dialog.close();
}

function showToast(message) {
  const toast = document.getElementById("toast");
  toast.innerHTML = message;
  toast.classList.add("show");
  clearTimeout(showToast.timeout);
  showToast.timeout = setTimeout(() => toast.classList.remove("show"), 2800);
}

function updateNetworkStatus() {
  const status = document.getElementById("networkStatus");
  if (!status) return;
  const online = navigator.onLine;
  status.classList.toggle("offline", !online);
  status.innerHTML = online
    ? `<i data-lucide="wifi"></i><span>Çevrimiçi</span>`
    : `<i data-lucide="wifi-off"></i><span>Çevrimdışı mod</span>`;
  lucide.createIcons();
  if (!online) {
    showToast("Çevrimdışı mod aktif. Kayıtlı liste ve market karşılaştırmaları kullanılabilir.");
  }
}

function escapeHtml(value) {
  return String(value ?? "")
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;")
    .replaceAll("'", "&#39;");
}

function inlineJsArg(value) {
  // JSON'in çift tırnaklı JS stringini HTML attribute bağlamında kaçırır.
  return escapeHtml(JSON.stringify(String(value ?? "")));
}

function safeHttpUrl(value) {
  try {
    const url = new URL(String(value || ""), window.location.origin);
    return ["http:", "https:"].includes(url.protocol) ? url.href : "#";
  } catch {
    return "#";
  }
}

function getOrCreateDeviceId() {
  const storageKey = "almadan_device_id";
  let deviceId = localStorage.getItem(storageKey);

  if (!deviceId) {
    deviceId = globalThis.crypto?.randomUUID
      ? globalThis.crypto.randomUUID()
      : `device-${Date.now()}-${Math.random().toString(16).slice(2)}`;
    localStorage.setItem(storageKey, deviceId);
  }

  return deviceId;
}

function togglePhoneField() {
  // Telefon artık her zaman zorunlu (bildirim tercihinden bağımsız) --
  // alan her durumda görünür kalır.
  const phoneField = document.getElementById("phoneFieldLabel");
  if (phoneField) {
    phoneField.style.display = "block";
  }
}

window.openProduct = openProduct;
window.closeDialog = closeDialog;
window.trackParsedProduct = trackParsedProduct;
window.updateProductPrice = updateProductPrice;
window.refreshSingleProduct = refreshSingleProduct;
window.removeTrackedProduct = removeTrackedProduct;
window.refreshProductComparison = refreshProductComparison;
window.submitAuth = submitAuth;
window.logoutAccount = logoutAccount;
window.showAccount = showAccount;
window.showForgotPassword = showForgotPassword;
window.sendPasswordReset = sendPasswordReset;
window.submitPasswordReset = submitPasswordReset;
window.enablePushNotifications = enablePushNotifications;
window.disablePushNotifications = disablePushNotifications;
window.trackSearchResultProduct = trackSearchResultProduct;
window.togglePhoneField = togglePhoneField;
window.toggleProfilePhoneField = toggleProfilePhoneField;
window.saveProfileSettings = saveProfileSettings;

// NEW FUNCTIONS EXPORTS
window.toggleTheme = toggleTheme;
window.addQuickCartItem = addQuickCartItem;
window.clearCart = clearCart;
window.toggleCartItem = toggleCartItem;
window.removeCartItem = removeCartItem;
window.shareCartList = shareCartList;
window.toggleScannerArea = toggleScannerArea;
window.runBarcodeScan = runBarcodeScan;
window.runOcrScan = runOcrScan;
window.switchOptimizerMode = switchOptimizerMode;
window.startVoiceSearch = startVoiceSearch;
window.closeSizeSelectorDialog = closeSizeSelectorDialog;
window.addGenericCartItemWithSize = addGenericCartItemWithSize;
window.addGenericCartItemWithCustomSize = addGenericCartItemWithCustomSize;
window.addGenericCartItemWithoutSize = addGenericCartItemWithoutSize;
window.updateUserLocation = updateUserLocation;
window.updateMaxDistance = updateMaxDistance;
window.removePendingReceiptItem = removePendingReceiptItem;
window.cancelReceiptReview = cancelReceiptReview;
window.savePendingReceipt = savePendingReceipt;
window.scanAnotherReceipt = scanAnotherReceipt;
window.goToReceiptHistory = goToReceiptHistory;
window.deleteReceipt = deleteReceipt;


/* PREMIUM KOYU TEMA (light -> dark -> amoled -> light) */
function applyTheme() {
  const isDark = state.theme === "dark" || state.theme === "amoled";
  const isAmoled = state.theme === "amoled";
  document.documentElement.classList.toggle("dark-theme", isDark);
  document.body.classList.toggle("dark-theme", isDark);
  document.documentElement.classList.toggle("amoled-theme", isAmoled);
  document.body.classList.toggle("amoled-theme", isAmoled);
  const themeBtn = document.getElementById("themeToggleButton");
  if (themeBtn) {
    themeBtn.innerHTML = state.theme === "light" ? _MOON_SVG : (state.theme === "dark" ? _AMOLED_SVG : _SUN_SVG);
    themeBtn.setAttribute("aria-label", state.theme === "light" ? "Koyu temaya geç" : (state.theme === "dark" ? "AMOLED temaya geç" : "Açık temaya geç"));
  }
}

function toggleTheme() {
  state.theme = state.theme === "light" ? "dark" : (state.theme === "dark" ? "amoled" : "light");
  localStorage.setItem("almadan_theme", state.theme);
  applyTheme();
  renderSavingsCharts();
  renderReceiptCharts();
}


/* SEPETİM & ALIVERİŞ LİSTEM */
function addQuickCartItem() {
  const input = document.getElementById("quickCartInput");
  const val = input.value.trim();
  if (!val) return;

  const hasSize = /\d+\s*(ml|l|g|gr|kg|li|'lu|'li|'lü|'lu|'lü|adet|porsiyon|servis)/i.test(val);
  const lowerVal = val.toLowerCase();
  const isGeneric = Object.keys(genericProductSizes).some(key => lowerVal === key || lowerVal.includes(key));

  input.value = "";

  if (isGeneric && !hasSize) {
    showSizeSelectorDialog(val);
    return;
  }

  const newItem = {
    id: "cart-" + Date.now(),
    name: val,
    checked: false,
    quantity: 1,
    updated_at: new Date().toISOString(),
  };

  state.cart.push(newItem);
  saveCartToLocalStorage();
  renderCart();

  if (state.sharedListId) {
    syncSharedListWithServer();
  }
}

function clearCart() {
  if (state.cart.length === 0) return;
  const confirmed = window.confirm("Tüm sepeti temizlemek istediğine emin misin?");
  if (!confirmed) return;

  state.cart = [];
  saveCartToLocalStorage();
  renderCart();

  if (state.sharedListId) {
    syncSharedListWithServer();
  }
}

function toggleCartItem(itemId) {
  state.cart = state.cart.map(item => {
    if (item.id === itemId) {
      return {
        ...item,
        checked: !item.checked,
        updated_at: new Date().toISOString(),
      };
    }
    return item;
  });
  saveCartToLocalStorage();
  renderCart();

  if (state.sharedListId) {
    syncSharedListWithServer();
  }
}

function removeCartItem(itemId) {
  state.cart = state.cart.filter(item => item.id !== itemId);
  saveCartToLocalStorage();
  renderCart();

  if (state.sharedListId) {
    syncSharedListWithServer();
  }
}

function updateCartQuantity(itemId, value) {
  const quantity = Math.max(1, Math.min(99, Number.parseInt(value, 10) || 1));
  state.cart = state.cart.map(item => (
    item.id === itemId
      ? { ...item, quantity, updated_at: new Date().toISOString() }
      : item
  ));
  saveCartToLocalStorage();
  renderCart();
  if (state.sharedListId) syncSharedListWithServer();
}

let _cartSyncTimer = null;

function saveCartToLocalStorage() {
  localStorage.setItem("almadan_cart", JSON.stringify(state.cart));
  syncCartToBackend();
}

// Hesaba bağlı senkronizasyon -- her mutasyonda çağrılır, kısa bir
// debounce ile (hızlı ardışık değişikliklerde tek istek atsın).
function syncCartToBackend() {
  if (!state.auth.authenticated) return;
  clearTimeout(_cartSyncTimer);
  _cartSyncTimer = setTimeout(async () => {
    try {
      await api("/api/cart", {
        method: "POST",
        body: JSON.stringify({ items: state.cart }),
      });
    } catch (error) {
      console.warn("Sepet senkronize edilemedi:", error.message);
    }
  }, 600);
}

// Giriş/kayıt sonrası veya sayfa açılışında (oturum zaten varsa) hesaptaki
// sepeti çeker. Cihazdaki yerel sepet boşsa doğrudan hesaptakini kullanır;
// yerelde veri varsa (misafirken eklenmiş olabilir) hesaptakiyle birleştirir.
async function loadCartFromBackend() {
  if (!state.auth.authenticated) return;
  try {
    const res = await api("/api/cart");
    const remoteItems = res.items || [];
    if (state.cart.length === 0) {
      state.cart = remoteItems;
    } else {
      const existingIds = new Set(state.cart.map((i) => i.id));
      state.cart = [...state.cart, ...remoteItems.filter((i) => !existingIds.has(i.id))];
    }
    localStorage.setItem("almadan_cart", JSON.stringify(state.cart));
    if (state.activeView === "cart") renderCart();
  } catch (error) {
    console.warn("Sepet hesaptan yüklenemedi:", error.message);
  }
}


/* SCANNERS AND OCR SIMULATION */
function toggleScannerArea(type) {
  const area = document.getElementById("barcodeOcrInputArea");
  const ocr = document.getElementById("receiptOcrUploadArea");

  if (type === "barcode") {
    // #51: Sepetteki barkod tarama da tek yeniden kullanılabilir barkod bileşenini açar
    if (ocr) ocr.classList.add("hidden");
    if (area) area.classList.add("hidden");
    openBarcodeScanner({ mode: "cart" });
  } else {
    closeMainBarcodeScanner();
    if (!area || !ocr) return;
    const isHidden = ocr.classList.contains("hidden");
    area.classList.toggle("hidden", !isHidden);
    ocr.classList.toggle("hidden", !isHidden);
  }
}

function updateBarcodeScanStatus(message) {
  const status = document.getElementById("barcodeScanStatus");
  if (status) status.textContent = message;
}

async function startLiveBarcodeScanner() {
  const reader = document.getElementById("html5QrCodeReader");
  if (!reader) return;
  if (liveBarcodeScannerRunning) return;
  updateBarcodeScanStatus("Kamera tarayıcı hazırlanıyor…");
  try {
    await ensureHtml5Qrcode();
  } catch {
    updateBarcodeScanStatus("Kamera tarayıcı kütüphanesi yüklenemedi.");
    showToast("Barkod tarayıcı yüklenemedi. İnternet bağlantını kontrol et.");
    document.getElementById("barcodeFallbackArea")?.classList.remove("hidden");
    return;
  }

  liveBarcodeScanLocked = false;
  lastLiveBarcode = "";
  updateBarcodeScanStatus("Kamera izni bekleniyor…");

  try {
    if (!liveBarcodeScanner) {
      liveBarcodeScanner = new Html5Qrcode("html5QrCodeReader", {
        verbose: false,
      });
    }
    await liveBarcodeScanner.start(
      { facingMode: "environment", advanced: [{ zoom: 1.5 }] },
      {
        fps: 20,
        qrbox: (viewfinderWidth, viewfinderHeight) => ({
          width:  Math.floor(viewfinderWidth  * 0.92),
          height: Math.floor(viewfinderHeight * 0.28),
        }),
        aspectRatio: 1.777778,
        disableFlip: false,
        formatsToSupport: [
          Html5QrcodeSupportedFormats.EAN_13,
          Html5QrcodeSupportedFormats.EAN_8,
          Html5QrcodeSupportedFormats.UPC_A,
          Html5QrcodeSupportedFormats.UPC_E,
          Html5QrcodeSupportedFormats.CODE_128,
          Html5QrcodeSupportedFormats.CODE_39,
        ],
      },
      async (decodedText) => {
        const code = String(decodedText || "").replace(/\D/g, "");
        const validLen = [8, 12, 13].includes(code.length);
        if (liveBarcodeScanLocked || code === lastLiveBarcode || !validLen) return;
        liveBarcodeScanLocked = true;
        lastLiveBarcode = code;
        updateBarcodeScanStatus(`${code} okundu. Ürün sorgulanıyor...`);
        await stopLiveBarcodeScanner();
        await lookupAndAddBarcode(code);
      },
      () => {},
    );
    liveBarcodeScannerRunning = true;
    updateBarcodeScanStatus("Barkodu çerçevenin içine hizala.");
  } catch (error) {
    liveBarcodeScannerRunning = false;
    liveBarcodeScanLocked = false;
    updateBarcodeScanStatus("Kamera başlatılamadı.");
    showToast(`Kamera açılamadı: ${escapeHtml(String(error.message || error))}`);
    document.getElementById("barcodeFallbackArea")?.classList.remove("hidden");
  }
}

async function stopLiveBarcodeScanner() {
  if (!liveBarcodeScanner || !liveBarcodeScannerRunning) {
    updateBarcodeScanStatus("Tarayıcı durduruldu.");
    return;
  }
  try {
    await liveBarcodeScanner.stop();
    liveBarcodeScanner.clear();
  } catch (error) {
    console.warn("Barkod kamerasi durdurulamadi:", error);
  } finally {
    liveBarcodeScannerRunning = false;
    updateBarcodeScanStatus("Tarayıcı durduruldu.");
  }
}

async function runBarcodeScan() {
  const code = (document.getElementById("barcodeSelector").value || "").trim();
  if (!code) {
    showToast("Barkod numarasını yaz.");
    return;
  }

  await lookupAndAddBarcode(code);
}

async function lookupAndAddBarcode(code) {
  const cleanCode = String(code || "").replace(/\D/g, "");
  if (![8, 12, 13].includes(cleanCode.length)) {
    showToast("Geçersiz barkod. EAN-8, EAN-13 veya UPC-A formatında olmalıdır.");
    liveBarcodeScanLocked = false;
    return;
  }

  updateBarcodeScanStatus("Ürün sorgulanıyor…");
  showToast("Barkod taranıyor…");

  let res;
  try {
    res = await api(`/api/barcode/${cleanCode}`);
    console.info(`[Barkod] ${cleanCode} → found=${res.found} source=${res.source || "?"}`);
  } catch (error) {
    console.error(`[Barkod] API hatası (${cleanCode}):`, error.message);
    updateBarcodeScanStatus("");
    showBarcodeManualEntry(cleanCode, `Sunucu hatası: ${error.message}`);
    liveBarcodeScanLocked = false;
    return;
  }

  if (res.found) {
    const existingIndex = state.cart.findIndex(item => item.barcode === cleanCode);
    if (existingIndex >= 0) {
      const existing = state.cart[existingIndex];
      state.cart[existingIndex] = {
        ...existing,
        quantity: Math.min(99, Number(existing.quantity || 1) + 1),
        updated_at: new Date().toISOString(),
      };
      showToast(`Miktar artırıldı: ${escapeHtml(res.title)}`);
    } else {
      state.cart.push({
        id: "cart-" + Date.now(),
        name: res.title,
        brand: res.brand || "",
        image_url: res.image_url || "",
        barcode: cleanCode,
        category: res.suggested_category || "general",
        checked: false,
        quantity: 1,
        updated_at: new Date().toISOString(),
      });
      showToast(`Eklendi: ${escapeHtml(res.title)}`);
    }
    saveCartToLocalStorage();
    renderCart();
    if (state.sharedListId) syncSharedListWithServer();
    updateBarcodeScanStatus("");

    // Fiyat karşılaştırması: suggested_category kullanarak doğru mağazalarda ara
    if (res.search_query) {
      const hasResults = res.results && res.results.length > 0;
      if (hasResults) {
        showSearchResults({
          products: res.results,
          query: res.search_query,
          category: res.suggested_category || "general",
          market_analysis: res.market_analysis,
        });
      } else {
        showBarcodeCategoryMismatch(res.title, res.search_query, res.suggested_category || "general");
      }
    }
  } else {
    // Ürün hiçbir kaynakta bulunamadı → Manuel giriş seçeneği sun
    console.warn(`[Barkod] ${cleanCode} bulunamadı (allow_manual=${res.allow_manual}):`, res.message);
    updateBarcodeScanStatus("");
    if (res.allow_manual) {
      showBarcodeManualEntry(cleanCode, res.message);
    } else {
      showToast(res.message || "Barkod bulunamadı.");
    }
    liveBarcodeScanLocked = false;
  }
}

const _CATEGORY_LABELS = {
  electronics: { label: "Teknoloji mağazaları", icon: "cpu", stores: "Teknosa, Vatan, MediaMarkt, Trendyol" },
  grocery:     { label: "Market zinciri",        icon: "shopping-basket", stores: "Migros, CarrefourSA, Trendyol" },
  cosmetics:   { label: "Kozmetik mağazaları",   icon: "sparkles", stores: "Gratis, Rossmann, Watsons" },
  fashion:     { label: "Moda mağazaları",        icon: "shirt", stores: "LCW, DeFacto, Trendyol" },
  home:        { label: "Ev & yaşam mağazaları", icon: "sofa", stores: "IKEA, Karaca, Koçtaş" },
  general:     { label: "Tüm pazaryerleri",       icon: "store", stores: "Trendyol, Hepsiburada, Amazon" },
};

function showBarcodeCategoryMismatch(productTitle, searchQuery, suggestedCategory) {
  const dialog = document.getElementById("productDialog");
  const content = document.getElementById("dialogContent");
  if (!dialog || !content) return;

  const catInfo = _CATEGORY_LABELS[suggestedCategory] || _CATEGORY_LABELS.general;
  const wrongCat = suggestedCategory === "grocery" ? "teknoloji" : suggestedCategory === "electronics" ? "market" : "yanlış kategori";

  content.innerHTML = `
    <div class="dialog-body" style="max-width: 420px;">
      <div style="display: flex; align-items: center; gap: 10px; margin-bottom: 16px;">
        <div style="width: 40px; height: 40px; background: rgba(40,122,80,0.1); border-radius: 50%; display: flex; align-items: center; justify-content: center; flex-shrink: 0;">
          <i data-lucide="${catInfo.icon}" style="width: 18px; height: 18px; color: var(--green-ink);"></i>
        </div>
        <div>
          <h3 style="margin: 0 0 2px; font-size: 16px;">Ürün sepete eklendi</h3>
          <p style="margin: 0; font-size: 12px; color: var(--ink-light);">${escapeHtml(productTitle)}</p>
        </div>
      </div>

      <div style="background: rgba(230,168,23,0.07); border: 1px solid rgba(230,168,23,0.2); border-radius: 10px; padding: 12px 14px; margin-bottom: 16px;">
        <div style="font-size: 13px; font-weight: 700; color: #b8860b; margin-bottom: 4px; display: flex; align-items: center; gap: 6px;">
          <i data-lucide="alert-triangle" style="width: 14px; height: 14px; flex-shrink: 0;"></i>
          Bu ürün ${wrongCat} envanterinde bulunamadı
        </div>
        <p style="margin: 0; font-size: 12px; color: var(--ink); line-height: 1.5;">
          "<strong>${escapeHtml(productTitle)}</strong>" gıda marketi değil, <strong>${catInfo.label}</strong>nda satılır.
          Fiyat karşılaştırması için doğru mağazalarda arama yapabilirsin.
        </p>
      </div>

      <div style="background: rgba(40,122,80,0.05); border: 1px solid rgba(40,122,80,0.15); border-radius: 10px; padding: 12px 14px; margin-bottom: 16px; font-size: 12px; color: var(--ink-light);">
        <i data-lucide="store" style="width: 13px; height: 13px; margin-right: 4px; vertical-align: middle;"></i>
        <strong>Taranacak mağazalar:</strong> ${catInfo.stores}
      </div>

      <div style="display: flex; gap: 10px;">
        <button class="secondary-button" style="flex: 1;" onclick="closeDialog()">Kapat</button>
        <button class="primary-button" style="flex: 2; display: flex; align-items: center; justify-content: center; gap: 6px;"
          onclick="closeDialog(); triggerCategorySearch(${inlineJsArg(searchQuery)}, ${inlineJsArg(suggestedCategory)})">
          <i data-lucide="search" style="width: 14px; height: 14px;"></i>
          ${catInfo.label}nda Ara
        </button>
      </div>
    </div>
  `;
  if (!dialog.open) dialog.showModal();
  lucide.createIcons();
}

function syncSearchUrlParams(query, opts = {}) {
  try {
    const url = new URL(window.location.href);
    url.pathname = "/ara";
    if (query) url.searchParams.set("q", query.replace(/\u200b/g, "").trim());
    if (opts.category && opts.category !== "general") url.searchParams.set("category", opts.category);
    else url.searchParams.delete("category");
    if (opts.sort) url.searchParams.set("sort", opts.sort);
    else url.searchParams.delete("sort");
    if (opts.min_price != null && opts.min_price !== "") url.searchParams.set("min_price", String(opts.min_price));
    else url.searchParams.delete("min_price");
    if (opts.max_price != null && opts.max_price !== "") url.searchParams.set("max_price", String(opts.max_price));
    else url.searchParams.delete("max_price");
    if (opts.skip) url.searchParams.set("skip", "1");
    else url.searchParams.delete("skip");
    window.history.replaceState({}, "", url.pathname + url.search);
  } catch {}
}

let _guidedState = null;

function _guidedComposeQuery(st) {
  if (!st) return "";
  let base = st.term;
  const appends = [];
  for (const sel of st.selections) {
    if (!sel) continue;
    if (sel.replace_base && sel.append) {
      base = sel.append;
    } else if (sel.append) {
      appends.push(sel.append);
    }
  }
  const parts = [base, ...appends].filter(Boolean);
  // Tekrarlı kelime parçalarını temizle
  return parts.join(" ").replace(/\s+/g, " ").trim();
}

function _guidedStepOptions(gf, stepIdx, branchKey) {
  const step = (gf.steps || [])[stepIdx];
  if (!step) return [];
  const branches = gf.branches || {};
  if (branchKey && branches[branchKey] && branches[branchKey][step.id]) {
    return branches[branchKey][step.id];
  }
  return step.options || [];
}

function openGuidedDisambiguationWizard(gf, category) {
  _guidedState = {
    gf,
    category: category || gf.search_category || "general",
    term: gf.term || "",
    stepIndex: 0,
    branchKey: null,
    selections: [],
    sort: gf.default_sort || "price_asc",
    min_price: null,
    max_price: null,
    budgetLabel: "",
  };
  renderGuidedWizard();
}

function renderGuidedWizard() {
  const dialog = document.getElementById("productDialog");
  const content = document.getElementById("dialogContent");
  const st = _guidedState;
  if (!dialog || !content || !st) return;

  const gf = st.gf;
  const steps = Array.isArray(gf.steps) && gf.steps.length > 0
    ? gf.steps
    : [{ id: "pick", title: "Seçim", question: gf.question, options: gf.options || [] }];
  const currentStep = steps[Math.min(st.stepIndex, steps.length - 1)];
  const currentOptions = _guidedStepOptions(gf, Math.min(st.stepIndex, steps.length - 1), st.branchKey);
  const previewQuery = _guidedComposeQuery(st);
  const budgetOpts = Array.isArray(gf.budget_options) ? gf.budget_options : [];

  const stepsHeaderHtml = steps.map((s, idx) => {
    const done = idx < st.stepIndex && st.selections[idx];
    const active = idx === st.stepIndex;
    const chosenLabel = st.selections[idx]?.label;
    return `
      <button type="button" class="guided-step-pill ${active ? "active" : ""} ${done ? "done" : ""}"
        onclick="guidedJumpToStep(${idx})">
        <span class="guided-step-num">${done ? "✓" : idx + 1}</span>
        <span>${escapeHtml(done && chosenLabel ? chosenLabel : s.title)}</span>
      </button>
    `;
  }).join("");

  const budgetHtml = budgetOpts.length > 0 ? `
    <div class="guided-budget-section">
      <span class="guided-budget-label">Bütçe (opsiyonel):</span>
      <div class="guided-chips-grid guided-chips-compact">
        ${budgetOpts.map((b, bi) => {
          const isSel = st.budgetLabel === b.label;
          return `
            <button type="button" class="guided-chip guided-chip-sm ${isSel ? "selected" : ""}"
              onclick="guidedToggleBudget(${bi})">
              ${escapeHtml(b.label)}
            </button>
          `;
        }).join("")}
      </div>
    </div>
  ` : "";

  const unitHintHtml = gf.default_sort === "unit_asc"
    ? `<p class="guided-unit-hint"><i data-lucide="scale" style="width:13px;height:13px;"></i> Birim fiyat (₺/L · ₺/kg · ₺/ml · ₺/adet) otomatik hesaplanır ve varsayılan sıralanır.</p>`
    : "";

  content.innerHTML = `
    <div class="dialog-body guided-wizard" style="padding: 24px 20px;">
      <div class="guided-wizard-eyebrow">
        <i data-lucide="sparkles" style="width:14px;height:14px;"></i>
        <span>Akıllı Netleştirme · Adım ${Math.min(st.stepIndex + 1, steps.length)} / ${steps.length}</span>
      </div>
      <div class="guided-steps-bar" role="tablist" aria-label="Netleştirme adımları">
        ${stepsHeaderHtml}
      </div>
      <h2 class="guided-question">${escapeHtml(currentStep.question || gf.question)}</h2>
      <p class="guided-preview">Hedef arama: <strong>${escapeHtml(previewQuery)}</strong>${st.budgetLabel ? ` · <span>${escapeHtml(st.budgetLabel)}</span>` : ""}</p>
      <div class="guided-chips-grid">
        ${currentOptions.map((opt, oi) => `
          <button type="button" class="guided-chip ${st.selections[st.stepIndex]?.label === opt.label ? "selected" : ""}"
            onclick="guidedSelectOption(${oi})">
            ${escapeHtml(opt.label)}
          </button>
        `).join("")}
      </div>
      ${budgetHtml}
      ${unitHintHtml}
      <div class="guided-wizard-actions">
        ${st.stepIndex > 0 ? `<button type="button" class="secondary-button" style="height:auto;padding:9px 14px;" onclick="guidedJumpToStep(${st.stepIndex - 1})">← Geri</button>` : ""}
        <button type="button" class="primary-button" style="height:auto;padding:10px 18px;flex:1;"
          onclick="guidedExecuteSearch(false)">
          <i data-lucide="search" style="width:14px;height:14px;margin-right:5px;"></i>
          "${escapeHtml(previewQuery)}" Sonuçlarını Göster
        </button>
        <button type="button" class="guided-skip-link" onclick="guidedExecuteSearch(true)">
          Tüm sonuçları gör
        </button>
      </div>
    </div>
  `;
  if (!dialog.open) dialog.showModal();
  lucide.createIcons();
}

function guidedJumpToStep(idx) {
  if (!_guidedState) return;
  _guidedState.stepIndex = Math.max(0, idx);
  renderGuidedWizard();
}

function guidedToggleBudget(budgetIdx) {
  if (!_guidedState) return;
  const b = (_guidedState.gf.budget_options || [])[budgetIdx];
  if (!b) return;
  if (_guidedState.budgetLabel === b.label) {
    _guidedState.budgetLabel = "";
    _guidedState.min_price = null;
    _guidedState.max_price = null;
  } else {
    _guidedState.budgetLabel = b.label;
    _guidedState.min_price = b.min_price ?? null;
    _guidedState.max_price = b.max_price ?? null;
  }
  syncSearchUrlParams(_guidedComposeQuery(_guidedState), {
    category: _guidedState.category,
    sort: _guidedState.sort,
    min_price: _guidedState.min_price,
    max_price: _guidedState.max_price,
  });
  renderGuidedWizard();
}

function guidedSelectOption(optionIdx) {
  const st = _guidedState;
  if (!st) return;
  const steps = st.gf.steps || [];
  const opts = _guidedStepOptions(st.gf, st.stepIndex, st.branchKey);
  const opt = opts[optionIdx];
  if (!opt) return;

  st.selections[st.stepIndex] = opt;
  // Adım 1 değiştiyse sonraki adımların eski seçimlerini ve dalı güncelle
  if (st.stepIndex === 0 && opt.next_branch) {
    st.branchKey = opt.next_branch;
    st.selections = [opt];
  }
  if (opt.sort) {
    st.sort = opt.sort;
  }

  const nextQuery = _guidedComposeQuery(st);
  syncSearchUrlParams(nextQuery, {
    category: st.category,
    sort: st.sort,
    min_price: st.min_price,
    max_price: st.max_price,
  });

  if (st.stepIndex + 1 < steps.length) {
    st.stepIndex += 1;
    renderGuidedWizard();
  } else {
    guidedExecuteSearch(false);
  }
}

function guidedExecuteSearch(skipAll) {
  const st = _guidedState;
  if (!st) return;
  const finalQuery = skipAll ? st.term : _guidedComposeQuery(st);
  resolveClarificationSearch(finalQuery, st.category, {
    skip: true,
    sort: st.sort,
    min_price: st.min_price,
    max_price: st.max_price,
  });
}

function resolveClarificationSearch(query, category, opts = {}) {
  // Daraltma chip'lerinden gelen sorguyu doğrudan API'ye gönderir ve URL'yi anlık günceller.
  const cleanQ = String(query || "").replace(/\u200b/g, "").trim();
  const input = document.getElementById("productUrl");
  if (input && cleanQ) input.value = cleanQ;

  syncSearchUrlParams(cleanQ, {
    category: category || "general",
    sort: opts.sort || "",
    min_price: opts.min_price,
    max_price: opts.max_price,
    skip: Boolean(opts.skip),
  });

  const overlay = document.getElementById("quantumScanOverlay");
  if (overlay) overlay.style.display = "flex";

  const searchMode = document.getElementById("globalModeCheckbox")?.checked ? "global" : "hybrid";
  let searchUrl = `/api/search?query=${encodeURIComponent(cleanQ)}&category=${encodeURIComponent(category || "general")}&mode=${encodeURIComponent(searchMode)}`;
  if (opts.skip || String(query || "").includes("\u200b")) {
    searchUrl += "&skip_clarification=true";
  }
  if (opts.sort) {
    searchUrl += `&sort=${encodeURIComponent(opts.sort)}`;
  }
  if (opts.min_price != null && opts.min_price !== "") {
    searchUrl += `&min_price=${encodeURIComponent(opts.min_price)}`;
  }
  if (opts.max_price != null && opts.max_price !== "") {
    searchUrl += `&max_price=${encodeURIComponent(opts.max_price)}`;
  }
  if (state.userCoords && searchMode !== "global") {
    searchUrl += `&lat=${state.userCoords.lat}&lon=${state.userCoords.lng}`;
  }

  api(searchUrl, { timeoutMs: SEARCH_TIMEOUT_MS })
    .then(results => showSearchResults(results))
    .catch((err) => showSearchError(cleanQ, err))
    .finally(() => { if (overlay) overlay.style.display = "none"; });
}

window.guidedJumpToStep = guidedJumpToStep;
window.guidedToggleBudget = guidedToggleBudget;
window.guidedSelectOption = guidedSelectOption;
window.guidedExecuteSearch = guidedExecuteSearch;
window.resolveClarificationSearch = resolveClarificationSearch;

function triggerCategorySearch(query, category) {
  // Arama kutusuna yaz ve doğru kategoride aramayı başlat
  const input = document.getElementById("productUrl");
  const selector = document.getElementById("searchCategorySelector");
  if (input) input.value = query;
  if (selector) selector.value = category;

  // Overlay'i göster ve aramayı tetikle
  const overlay = document.getElementById("quantumScanOverlay");
  if (overlay) overlay.style.display = "flex";

  const searchMode = document.getElementById("globalModeCheckbox")?.checked ? "global" : "hybrid";
  let searchUrl = `/api/search?query=${encodeURIComponent(query)}&category=${encodeURIComponent(category)}&mode=${encodeURIComponent(searchMode)}`;
  if (state.userCoords && searchMode !== "global") {
    searchUrl += `&lat=${state.userCoords.lat}&lon=${state.userCoords.lng}`;
  }

  api(searchUrl, { timeoutMs: SEARCH_TIMEOUT_MS })
    .then(results => showSearchResults(results))
    .catch((err) => showSearchError(query, err))
    .finally(() => { if (overlay) overlay.style.display = "none"; });
}

function showBarcodeManualEntry(barcode, errorMsg) {
  const dialog = document.getElementById("productDialog");
  const content = document.getElementById("dialogContent");
  if (!dialog || !content) { showToast(errorMsg); return; }

  content.innerHTML = `
    <div class="dialog-body" style="max-width: 420px;">
      <div style="display: flex; align-items: center; gap: 10px; margin-bottom: 16px;">
        <div style="width: 40px; height: 40px; background: rgba(230,168,23,0.1); border-radius: 50%; display: flex; align-items: center; justify-content: center; flex-shrink: 0;">
          <i data-lucide="scan-barcode" style="width: 18px; height: 18px; color: #b8860b;"></i>
        </div>
        <div>
          <h3 style="margin: 0 0 2px; font-size: 16px;">Ürün Bulunamadı</h3>
          <p style="margin: 0; font-size: 12px; color: var(--ink-light);">Barkod: <code>${escapeHtml(barcode)}</code></p>
        </div>
      </div>

      <div class="page-guide" style="margin-bottom: 16px;">
        <i data-lucide="info"></i>
        <span style="font-size: 12px;">${escapeHtml(errorMsg || "Bu barkod veritabanlarımızda bulunamadı.")} Ürünü elle ekleyebilirsin.</span>
      </div>

      <div style="display: flex; flex-direction: column; gap: 10px;">
        <div>
          <label style="font-size: 12px; font-weight: 700; color: var(--ink-light); display: block; margin-bottom: 4px;">ÜRÜN ADI *</label>
          <input id="manualBarcodeTitle" class="form-input" placeholder="örn: Ülker Çikolata 80g" style="width: 100%;">
        </div>
        <div>
          <label style="font-size: 12px; font-weight: 700; color: var(--ink-light); display: block; margin-bottom: 4px;">MARKA (opsiyonel)</label>
          <input id="manualBarcodeBrand" class="form-input" placeholder="örn: Ülker" style="width: 100%;">
        </div>
      </div>

      <div style="display: flex; gap: 10px; margin-top: 16px;">
        <button class="secondary-button" style="flex: 1;" onclick="closeDialog()">İptal</button>
        <button class="primary-button" style="flex: 2;" onclick="submitManualBarcodeEntry(${inlineJsArg(barcode)})">
          <i data-lucide="plus" style="width: 14px; height: 14px; margin-right: 4px;"></i>Sepete Ekle
        </button>
      </div>
    </div>
  `;
  if (!dialog.open) dialog.showModal();
  lucide.createIcons();
  setTimeout(() => document.getElementById("manualBarcodeTitle")?.focus(), 100);
}

function submitManualBarcodeEntry(barcode) {
  const title = document.getElementById("manualBarcodeTitle")?.value.trim();
  const brand = document.getElementById("manualBarcodeBrand")?.value.trim() || "";
  if (!title) {
    document.getElementById("manualBarcodeTitle")?.focus();
    return;
  }
  state.cart.push({
    id: "cart-" + Date.now(),
    name: title,
    brand,
    image_url: "",
    barcode,
    checked: false,
    quantity: 1,
    updated_at: new Date().toISOString(),
  });
  saveCartToLocalStorage();
  renderCart();
  if (state.sharedListId) syncSharedListWithServer();
  closeDialog();
  showToast(`"${escapeHtml(title)}" sepete eklendi.`);
}

async function scanBarcodeImage(event) {
  const file = event.target.files?.[0];
  if (!file) return;

  if (!("BarcodeDetector" in window)) {
    showToast("Bu tarayıcı fotoğraftan barkod okumayı desteklemiyor. Barkod numarasını elle yazabilirsin.");
    return;
  }

  try {
    const detector = new BarcodeDetector({
      formats: ["ean_13", "ean_8", "upc_a", "upc_e"],
    });
    const bitmap = await createImageBitmap(file);
    const barcodes = await detector.detect(bitmap);
    bitmap.close();

    if (!barcodes.length) {
      showToast("Fotoğrafta okunabilir EAN barkodu bulunamadı.");
      return;
    }
    await lookupAndAddBarcode(barcodes[0].rawValue);
  } catch (error) {
    showToast(`Barkod okunamadı: ${escapeHtml(error.message)}`);
  } finally {
    event.target.value = "";
  }
}

async function previewReceiptFile(event) {
  const file = event.target.files?.[0];
  if (!file) return;
  const info = document.querySelector("#receiptOcrUploadArea .ocr-info");
  if (info) info.textContent = `${file.name} seçildi. Fiş şimdi işleniyor.`;
  await runOcrScan(event.target);
}

async function runOcrScan(sourceInput = null) {
  const cat = document.getElementById("ocrReceiptCategorySelector").value || "grocery";
  const cameraInput = document.getElementById("receiptImageInput");
  const galleryInput = document.getElementById("receiptGalleryInput");
  const receiptFile = sourceInput?.files?.[0]
    || cameraInput?.files?.[0]
    || galleryInput?.files?.[0];
  const button = document.getElementById("runOcrScanBtn");
  const status = document.getElementById("receiptUploadStatus");
  const panel = document.getElementById("receiptReviewPanel");
  if (!receiptFile) {
    if (status) {
      status.className = "receipt-upload-status";
      status.textContent = "Önce kameradan çekilmiş veya galeriden seçilmiş bir fiş görseli ekle.";
    }
    return;
  }

  if (button) {
    button.disabled = true;
    button.innerHTML = `<span class="spinner"></span> İşleniyor...`;
  }
  if (status) {
    status.className = "receipt-upload-status loading";
    status.innerHTML = `
      <div class="receipt-processing">
        <span class="spinner"></span>
        <div>
          <strong>İşleniyor...</strong>
          <p>Fiş yükleniyor; mağaza, tarih, ürün listesi ve toplam tutar tespit ediliyor.</p>
        </div>
      </div>
    `;
  }
  if (panel) {
    panel.classList.add("hidden");
    panel.innerHTML = "";
  }
  try {
    const imageBase64 = await readFileAsDataUrl(receiptFile);
    const res = await api("/api/ocr/receipt", {
      method: "POST",
      body: JSON.stringify({
        image_base64: imageBase64,
        category_hint: cat,
      })
    });

    const detectedItems = Array.isArray(res.detected_items) ? res.detected_items : [];
    state.pendingReceipt = {
      store: res.store || "Bilinmeyen mağaza",
      purchased_at: res.purchased_at || new Date().toISOString().slice(0, 10),
      payment_method: res.payment_method || "unknown",
      total: Number(res.total || 0),
      category: res.category || cat,
      receipt_info: Array.isArray(res.receipt_info) ? res.receipt_info : [],
      raw_ocr_text: res.raw_ocr_text || "",
      items: detectedItems.map((item) => ({
        title: item.title || "",
        price: Number(item.price || 0),
        quantity: Number(item.quantity || 1),
        category: item.category || res.category || cat,
      })),
    };
    renderReceiptReview();
    if (status) {
      status.className = "receipt-upload-status success";
      status.textContent = "Fiş başarıyla işlendi";
    }
    panel?.scrollIntoView({ behavior: "smooth", block: "nearest" });
    showToast("Fiş başarıyla işlendi.");
  } catch (error) {
    if (status) {
      status.className = "receipt-upload-status";
      status.textContent = error.message || "Fiş işleme tamamlanamadı.";
    }
    showToast(error.message || "Fiş işleme tamamlanamadı.");
  } finally {
    if (button) {
      button.disabled = false;
      button.textContent = "Fişi yeniden tara";
    }
  }
}

window.runDemoReceiptOcr = async function() {
  const cat = document.getElementById("ocrReceiptCategorySelector")?.value || "grocery";
  const status = document.getElementById("receiptUploadStatus");
  const panel = document.getElementById("receiptReviewPanel");
  const samplePayloadMap = {
    grocery: "mock_data",
    cosmetics: "data:image/png;base64,cosmetics_receipt",
    electronics: "data:image/png;base64,electronics_receipt",
  };
  if (status) {
    status.className = "receipt-upload-status loading";
    status.textContent = "Örnek fiş analiz ediliyor…";
  }
  try {
    const res = await api("/api/ocr/receipt", {
      method: "POST",
      body: JSON.stringify({
        image_base64: samplePayloadMap[cat] || "mock_data",
        category_hint: cat,
      }),
    });
    const detectedItems = Array.isArray(res.detected_items) ? res.detected_items : [];
    state.pendingReceipt = {
      demo: true,
      store: res.store || "migros",
      purchased_at: res.purchased_at || new Date().toISOString().slice(0, 10),
      payment_method: res.payment_method || "card",
      total: Number(res.total || 0),
      category: res.category || cat,
      receipt_info: Array.isArray(res.receipt_info) ? res.receipt_info : [],
      raw_ocr_text: res.raw_ocr_text || "",
      items: detectedItems.map((item) => ({
        title: item.title || "",
        price: Number(item.price || 0),
        quantity: Number(item.quantity || 1),
        category: item.category || res.category || cat,
      })),
    };
    renderReceiptReview();
    if (status) {
      status.className = "receipt-upload-status success";
      status.textContent = "Örnek fiş gösteriliyor — gerçek fişini yüklediğinde ürünler aynı şekilde listelenir.";
    }
    panel?.scrollIntoView({ behavior: "smooth", block: "nearest" });
    showToast("Örnek fiş okundu!");
  } catch (error) {
    showToast(error.message || "Örnek fiş okunamadı.");
  }
};

async function readFileAsDataUrl(file) {
  if (!("createImageBitmap" in window)) {
    return new Promise((resolve, reject) => {
      const reader = new FileReader();
      reader.onload = () => resolve(String(reader.result || ""));
      reader.onerror = () => reject(new Error("Fiş görseli okunamadı."));
      reader.readAsDataURL(file);
    });
  }

  const bitmap = await createImageBitmap(file);
  const maxSide = 1600;
  const scale = Math.min(1, maxSide / Math.max(bitmap.width, bitmap.height));
  const canvas = document.createElement("canvas");
  canvas.width = Math.max(1, Math.round(bitmap.width * scale));
  canvas.height = Math.max(1, Math.round(bitmap.height * scale));
  const context = canvas.getContext("2d");
  context.drawImage(bitmap, 0, 0, canvas.width, canvas.height);
  bitmap.close();
  return canvas.toDataURL("image/jpeg", 0.82);
}

function renderReceiptReview() {
  const panel = document.getElementById("receiptReviewPanel");
  const receipt = state.pendingReceipt;
  if (!panel || !receipt) return;
  const itemsList = Array.isArray(receipt.items) ? receipt.items : [];
  panel.classList.remove("hidden");
  panel.innerHTML = `
    <div class="receipt-success-card">
      <strong>${receipt.demo
        ? `Örnek fiş — yalnızca nasıl çalıştığını göstermek için (${itemsList.length} ürün)`
        : `Fiş Okundu — Bilgileri Kontrol Edip Kaydet (${itemsList.length} ürün)`}</strong>
    </div>
    <div class="receipt-review-meta">
      <label>Mağaza
        <input id="receiptReviewStore" value="${escapeHtml(receipt.store)}">
      </label>
      <label>Alışveriş tarihi
        <input id="receiptReviewDate" type="date" value="${escapeHtml(receipt.purchased_at.slice(0, 10))}">
      </label>
      <label>Ödeme yöntemi
        <select id="receiptReviewPayment">
          <option value="unknown" ${receipt.payment_method === "unknown" ? "selected" : ""}>Belirtilmedi</option>
          <option value="card" ${receipt.payment_method === "card" ? "selected" : ""}>Kart</option>
          <option value="cash" ${receipt.payment_method === "cash" ? "selected" : ""}>Nakit</option>
          <option value="meal_card" ${receipt.payment_method === "meal_card" ? "selected" : ""}>Yemek kartı</option>
          <option value="other" ${receipt.payment_method === "other" ? "selected" : ""}>Diğer</option>
        </select>
      </label>
      <label>Fiş toplamı
        <input id="receiptReviewTotal" type="number" min="0" step="0.01"
          value="${Number(receipt.total || calculatePendingReceiptTotal()).toFixed(2)}">
      </label>
    </div>
    <div class="receipt-verify-table-wrap">
      <table class="receipt-verify-table" aria-label="Fiş kalemleri doğrulama tablosu">
        <thead>
          <tr>
            <th>Ürün Adı</th>
            <th style="width:68px;">Adet</th>
            <th style="width:94px;">Birim (₺)</th>
            <th style="width:110px;">Kategori</th>
            <th style="width:86px;">Tutar</th>
            <th style="width:36px;"></th>
          </tr>
        </thead>
        <tbody>
          ${itemsList.map((item, idx) => {
            const qty = Number(item.quantity || 1);
            const price = Number(item.price || 0);
            return `
            <tr>
              <td data-label="Ürün adı" class="rv-name"><input type="text" aria-label="Ürün adı ${idx + 1}" value="${escapeHtml(item.title || "")}" onchange="updatePendingReceiptItem(${idx}, 'title', this.value)"></td>
              <td data-label="Adet"><input type="number" inputmode="decimal" min="0.1" step="0.1" aria-label="Adet ${idx + 1}" value="${qty}" onchange="updatePendingReceiptItem(${idx}, 'quantity', this.value)"></td>
              <td data-label="Birim ₺"><input type="number" inputmode="decimal" min="0" step="0.01" aria-label="Birim fiyat ${idx + 1}" value="${price.toFixed(2)}" onchange="updatePendingReceiptItem(${idx}, 'price', this.value)"></td>
              <td data-label="Kategori"><select aria-label="Kategori ${idx + 1}" onchange="updatePendingReceiptItem(${idx}, 'category', this.value)">${receiptCategoryOptions(item.category || "grocery")}</select></td>
              <td data-label="Tutar" class="rv-total"><strong id="receiptRowTotal-${idx}">${currency.format(price * qty)}</strong></td>
              <td class="rv-remove"><button type="button" class="icon-button light" onclick="removePendingReceiptItem(${idx})" title="Kalemi çıkar" aria-label="Satırı sil">✕</button></td>
            </tr>`;
          }).join("")}
        </tbody>
      </table>
    </div>
    <div style="margin:6px 0 12px;">
      <button type="button" class="secondary-button" style="font-size:12px;padding:6px 12px;" onclick="addPendingReceiptItem()">+ Satır Ekle</button>
    </div>
    <div class="receipt-review-actions">
      <button type="button" class="secondary-button" onclick="cancelReceiptReview()">Vazgeç</button>
      ${receipt.demo
        ? `<span style="font-size:12px;color:var(--ink-2);align-self:center;">Örnek fiş harcama geçmişine kaydedilmez. Kendi fişini yüklemek için kamerayı ya da galeriyi kullan.</span>`
        : `<button type="button" class="primary-button" onclick="savePendingReceipt()">
        <i data-lucide="receipt-text"></i> Kaydet
      </button>`}
    </div>
  `;
  lucide.createIcons();
}

function updatePendingReceiptItem(idx, field, value) {
  if (!state.pendingReceipt || !Array.isArray(state.pendingReceipt.items)) return;
  const item = state.pendingReceipt.items[idx];
  if (!item) return;
  if (field === "title" || field === "category") {
    item[field] = String(value || "").trim();
  } else {
    const num = parseFloat(String(value).replace(",", "."));
    item[field] = Number.isFinite(num) && num >= 0 ? num : 0;
  }
  const rowEl = document.getElementById(`receiptRowTotal-${idx}`);
  if (rowEl) rowEl.textContent = currency.format(Number(item.price || 0) * Number(item.quantity || 1));
  const totalEl = document.getElementById("receiptReviewTotal");
  const nextTotal = calculatePendingReceiptTotal();
  state.pendingReceipt.total = nextTotal;
  if (totalEl) totalEl.value = nextTotal.toFixed(2);
}

function addPendingReceiptItem() {
  if (!state.pendingReceipt) return;
  state.pendingReceipt.items = state.pendingReceipt.items || [];
  state.pendingReceipt.items.push({ title: "Yeni Ürün", quantity: 1, price: 0, category: "grocery" });
  renderReceiptReview();
}

function receiptCategoryOptions(selected) {
  const labels = {
    grocery: "Market",
    cosmetics: "Kozmetik",
    electronics: "Elektronik",
    fashion: "Giyim",
    supplement: "Takviye",
    health: "Sağlık",
    home: "Ev",
    other: "Diğer",
  };
  return Object.entries(labels).map(([value, label]) => (
    `<option value="${value}" ${value === selected ? "selected" : ""}>${label}</option>`
  )).join("");
}

function calculatePendingReceiptTotal() {
  return (state.pendingReceipt?.items || []).reduce(
    (total, item) => total + Number(item.price || 0) * Number(item.quantity || 1),
    0,
  );
}

function removePendingReceiptItem(index) {
  if (!state.pendingReceipt) return;
  state.pendingReceipt.items.splice(index, 1);
  renderReceiptReview();
}

function cancelReceiptReview() {
  state.pendingReceipt = null;
  const panel = document.getElementById("receiptReviewPanel");
  if (panel) {
    panel.classList.add("hidden");
    panel.innerHTML = "";
  }
}

async function savePendingReceipt() {
  if (!state.pendingReceipt) return;
  if (state.pendingReceipt.demo) {
    // Demo fişin uydurma kalemleri kullanıcının gerçek harcama geçmişine girmesin.
    showToast("Örnek fiş kaydedilmez — kendi fişini yükleyebilirsin.");
    return;
  }
  const items = (state.pendingReceipt.items || []).map((item) => ({
    title: String(item.title || "").trim(),
    price: Number(item.price || 0),
    quantity: Number(item.quantity || 1),
    category: item.category || "other",
  })).filter((item) => item.title);

  try {
    const savedStore = document.getElementById("receiptReviewStore").value.trim();
    const savedTotal = Number(document.getElementById("receiptReviewTotal").value || 0);
    await api("/api/receipts", {
      method: "POST",
      body: JSON.stringify({
        store: savedStore,
        purchased_at: document.getElementById("receiptReviewDate").value,
        payment_method: document.getElementById("receiptReviewPayment").value,
        total: savedTotal,
        items,
        raw_ocr_text: state.pendingReceipt.raw_ocr_text || "",
      }),
    });
    state.pendingReceipt = null;
    const receiptInput = document.getElementById("receiptImageInput");
    if (receiptInput) receiptInput.value = "";
    const receiptGalleryInput = document.getElementById("receiptGalleryInput");
    if (receiptGalleryInput) receiptGalleryInput.value = "";
    showReceiptSavedConfirmation(savedStore, savedTotal, items.length);
    showToast("Fiş harcama geçmişine kaydedildi.");
    await loadReceipts();
  } catch (error) {
    showToast(error.message);
  }
}

function showReceiptSavedConfirmation(store, total, itemCount) {
  const panel = document.getElementById("receiptReviewPanel");
  const status = document.getElementById("receiptUploadStatus");
  if (status) status.classList.add("hidden");
  if (!panel) return;
  panel.classList.remove("hidden");
  panel.innerHTML = `
    <div class="receipt-saved-card">
      <i data-lucide="circle-check-big"></i>
      <div>
        <strong>Fiş harcama geçmişine kaydedildi</strong>
        <p>${escapeHtml(store)} · ${itemCount} ürün · ${currency.format(total)}</p>
      </div>
    </div>
    <div class="receipt-review-actions">
      <button type="button" class="secondary-button" onclick="scanAnotherReceipt()">Başka fiş tara</button>
      <button type="button" class="primary-button" onclick="goToReceiptHistory()">
        <i data-lucide="wallet-cards"></i> Harcamalarıma git
      </button>
    </div>
  `;
  lucide.createIcons();
  panel.scrollIntoView({ behavior: "smooth", block: "nearest" });
}

function scanAnotherReceipt() {
  const panel = document.getElementById("receiptReviewPanel");
  const status = document.getElementById("receiptUploadStatus");
  const info = document.querySelector("#receiptOcrUploadArea .ocr-info");
  if (panel) {
    panel.classList.add("hidden");
    panel.innerHTML = "";
  }
  if (status) status.classList.add("hidden");
  if (info) info.textContent = "Fiş fotoğrafını seç. Ürünleri kontrol edip harcama geçmişine kaydet.";
  document.getElementById("receiptImageInput")?.click();
}

async function goToReceiptHistory() {
  switchView("savings");
  await loadReceipts(document.getElementById("receiptMonthFilter")?.value || "");
  document.querySelector(".receipt-analytics-section")?.scrollIntoView({
    behavior: "smooth",
    block: "start",
  });
}


/* SEPET EN İYİLEŞTİRİCİ MOTORU */
function switchOptimizerMode(mode) {
  state.optimizerMode = mode;
  document.getElementById("optModeSingle").classList.toggle("active", mode === "single");
  document.getElementById("optModeSplit").classList.toggle("active", mode === "split");
  renderCart();
}

function getItemCategory(name) {
  const lower = name.toLowerCase();
  const groceryKeywords = ["yağ", "yag", "seker", "şeker", "un", "bakliyat", "makarna", "pirinc", "pirinç", "mercimek", "salca", "salça", "cay", "çay", "kahve", "sut", "süt", "peynir", "zeytin", "yumurta", "deterjan", "sabun", "bulaşık", "çamaşır", "domates", "soğan", "patates", "ekmek", "yoğurt", "yogurt", "makarna", "salata", "su", "kola"];
  const electronicsKeywords = ["tv", "televizyon", "telefon", "kulaklik", "kulaklık", "laptop", "bilgisayar", "ekran", "kart", "gpu", "cpu", "islemci", "işlemci", "anakart", "ram", "ssd", "klavye", "mouse", "fare", "tablet", "kamera", "fotoğraf", "monitör", "monitor", "disk", "sabit disk", "bellek"];
  const fashionKeywords = ["elbise", "pantolon", "gomlek", "gömlek", "tshirt", "tişört", "ceket", "mont", "kaban", "hırka", "hirka", "kazak", "yelek", "ayakkabi", "ayakkabı", "bot", "çizme", "terlik", "corap", "çorap", "etek", "sort", "şort", "takim", "takım", "bluz", "sweatshirt", "sweat", "kemer", "cüzdan", "aksesuar"];
  const supplementKeywords = ["whey", "protein", "creatine", "kreatin", "gainer", "bcaa", "arginine", "arjinin", "supplement", "takviye", "karbonhidrat", "glutamine", "glutamin", "aminoasit", "preworkout", "vitamin", "kolajen", "collagen"];
  const cosmeticsKeywords = ["şampuan", "sampuan", "krem", "parfüm", "parfum", "ruj", "maskara", "fondöten", "oje", "far", "allık", "liner", "eyeliner", "saç kremi", "saç boyası", "tonik", "serum", "nemlendirici", "losyon", "gratis", "rossmann", "deodorant", "roll-on", "diş macunu", "dis macunu", "diş fırçası", "makyaj"];
  const healthKeywords = ["optik", "gözlük", "lens", "ebebek", "bebek", "mama", "bez", "medikal", "vitamin", "gnc", "takviye", "emzik", "biberon", "sağlık", "saglik", "joker", "babymall"];
  const homeKeywords = ["tencere", "tabak", "çatal", "kaşık", "bıçak", "mutfak", "züccaciye", "karaca", "ikea", "koçtaş", "koctas", "english home", "madame coco", "nevresim", "yastık", "yorgan", "perde", "mobilya", "dolap", "matkap", "boya", "yapı market", "yapi market", "bahçe", "bahce", "linens", "tekzen", "bauhaus", "bella maison", "jumbo", "korkmaz", "schafer", "porland", "pasabahce", "paşabahçe", "bernardo"];

  if (supplementKeywords.some(kw => lower.includes(kw))) return "supplement";
  if (electronicsKeywords.some(kw => lower.includes(kw))) return "electronics";
  if (cosmeticsKeywords.some(kw => lower.includes(kw))) return "cosmetics";
  if (fashionKeywords.some(kw => lower.includes(kw))) return "fashion";
  if (healthKeywords.some(kw => lower.includes(kw))) return "health";
  if (homeKeywords.some(kw => lower.includes(kw))) return "home";
  if (groceryKeywords.some(kw => lower.includes(kw))) return "grocery";

  return "grocery";
}

const CATEGORY_STORES = {
  grocery: ["bim", "a101", "sok", "hakmarekspres", "migros", "5mmigros", "migrosjet", "carrefoursa", "carrefoursagurme", "tarimkredi", "file", "macrocenter", "happycenter", "onurmarket", "mopas", "hakmar", "cagrimarket", "bizimtoptan", "metro", "secmarket", "trendyol", "hepsiburada", "amazon", "n11"],
  electronics: ["teknosa", "mediamarkt", "vatanbilgisayar", "troy", "gurgencer", "pozitifteknoloji", "samsung", "huawei", "mistore", "evkur", "cetmen", "yigitavm", "ozsanal", "itopya", "trendyol", "hepsiburada", "amazon", "n11"],
  fashion: ["lcwaikiki", "defacto", "koton", "mavi", "ltb", "colins", "boyner", "ozdilek", "beymen", "vakko", "altinyildiz", "kigili", "sarar", "suvari", "hatemoglu", "tudors", "ipekyol", "twist", "machka", "penti", "zara", "bershka", "pullandbear", "stradivarius", "massimodutti", "hm", "mango", "flo", "instreet", "deichmann", "ayakkabidunyasi", "superstep", "sportive", "decathlon", "trendyol", "hepsiburada", "amazon", "n11"],
  cosmetics: ["gratis", "watsons", "rossmann", "eveshop", "sephora", "sevil", "yvesrocher", "flormar", "goldenrose", "mac", "kikomilano", "boyner", "beymen", "trendyol", "hepsiburada", "amazon", "n11"],
  supplement: ["supplementler", "proteinocean", "gnc", "trendyol", "hepsiburada", "amazon", "n11"],
  health: ["atasunoptik", "opmaroptik", "eleganceoptik", "mertoptik", "ebebek", "babymall", "joker", "gnc"],
  home: ["karaca", "pasabahce", "bernardo", "jumbo", "korkmaz", "schafer", "porland", "hisar", "englishhome", "madamecoco", "linens", "bellamaison", "karacahome", "ikea", "koctas", "koctasfix", "bauhaus", "tekzen", "trendyol", "hepsiburada", "amazon", "n11"]
};

function getPricesForOptimizerItem(name) {
  const lower = name.toLowerCase();
  const category = getItemCategory(name);
  const stores = CATEGORY_STORES[category] || CATEGORY_STORES.grocery;

  let basePrice = 50.00;
  if (category === "electronics") {
    basePrice = 2500.00;
    if (lower.includes("kulaklık") || lower.includes("mouse") || lower.includes("klavye")) {
      basePrice = 450.00;
    }
  } else if (category === "supplement") {
    basePrice = 1200.00;
    if (lower.includes("whey") || lower.includes("hardline") || lower.includes("protein")) {
      basePrice = 2200.00;
    }
  } else if (category === "fashion") {
    basePrice = 350.00;
    if (lower.includes("çorap") || lower.includes("corap")) {
      basePrice = 80.00;
    }
  } else if (category === "cosmetics") {
    basePrice = 180.00;
    if (lower.includes("parfüm") || lower.includes("parfum")) {
      basePrice = 950.00;
    }
  } else if (category === "health") {
    basePrice = 150.00;
    if (lower.includes("gözlük") || lower.includes("lens") || lower.includes("optik")) {
      basePrice = 850.00;
    }
  } else if (category === "home") {
    basePrice = 300.00;
    if (lower.includes("matkap") || lower.includes("mobilya") || lower.includes("ikea")) {
      basePrice = 1200.00;
    }
  } else {
    if (lower.includes("yağ") || lower.includes("yag") || lower.includes("yudum")) {
      basePrice = 185.00;
    } else if (lower.includes("süt") || lower.includes("sut")) {
      basePrice = 28.00;
    } else if (lower.includes("peynir")) {
      basePrice = 85.00;
    } else if (lower.includes("un")) {
      basePrice = 75.00;
    } else if (lower.includes("çay") || lower.includes("cay")) {
      basePrice = 140.00;
    } else if (lower.includes("şeker") || lower.includes("seker")) {
      basePrice = 140.00;
    }
  }

  let hash = 0;
  for (let i = 0; i < name.length; i++) hash = name.charCodeAt(i) + ((hash << 5) - hash);

  const prices = {};
  stores.forEach((store, idx) => {
    const variance = 0.85 + ((Math.abs(hash + idx * 7) % 30) / 100);
    prices[store] = Math.round(basePrice * variance * 100) / 100;
  });

  return prices;
}


window.saveRestockTracking = async function(productId) {
  const enabled = document.getElementById("enableRestockTracking").checked;
  const extra_info = {};

  if (enabled) {
    const period = parseInt(document.getElementById("restockPeriodInput").value || 30, 10);
    const lastPurchased = document.getElementById("restockLastPurchasedInput").value || new Date().toISOString().split('T')[0];
    extra_info.restock_period_days = period;
    extra_info.last_purchased_date = lastPurchased;
  } else {
    extra_info.restock_period_days = null;
    extra_info.last_purchased_date = null;
  }

  try {
    const updated = await api(`/products/${productId}/extra-info`, {
      method: "POST",
      body: JSON.stringify({ extra_info }),
    });

    state.products = state.products.map((product) => (
      product.id === productId ? updated : product
    ));
    renderAll();
    showToast("Tüketim takip ayarları kaydedildi.");
    openProduct(productId);
  } catch (error) {
    showToast(error.message);
  }
};

window.updateFashionPrices = function(val) {
  const cards = document.querySelectorAll(".search-result-card");
  cards.forEach(card => {
    const basePrice = parseFloat(card.getAttribute("data-base-price") || 0);
    const baseOriginalPrice = parseFloat(card.getAttribute("data-base-original-price") || 0);

    let newPrice = basePrice;
    let newOriginalPrice = baseOriginalPrice;

    if (val === "M") {
      newPrice = basePrice * 1.05;
      newOriginalPrice = baseOriginalPrice ? baseOriginalPrice * 1.05 : 0;
    } else if (val === "L") {
      newPrice = basePrice * 1.10;
      newOriginalPrice = baseOriginalPrice ? baseOriginalPrice * 1.10 : 0;
    } else if (val === "XL") {
      newPrice = basePrice * 1.15;
      newOriginalPrice = baseOriginalPrice ? baseOriginalPrice * 1.15 : 0;
    } else if (val === "40") {
      newPrice = basePrice + 15;
      newOriginalPrice = baseOriginalPrice ? baseOriginalPrice + 15 : 0;
    } else if (val === "41") {
      newPrice = basePrice + 25;
      newOriginalPrice = baseOriginalPrice ? baseOriginalPrice + 25 : 0;
    } else if (val === "42") {
      newPrice = basePrice + 35;
      newOriginalPrice = baseOriginalPrice ? baseOriginalPrice + 35 : 0;
    }

    const priceStrong = card.querySelector(".price-display-strong");
    if (priceStrong) {
      priceStrong.innerText = currency.format(newPrice);
    }
    const origSpan = card.querySelector(".price-display-original");
    if (origSpan) {
      if (newOriginalPrice > newPrice) {
        origSpan.innerText = currency.format(newOriginalPrice);
        origSpan.style.display = "";
      } else {
        origSpan.style.display = "none";
      }
    }
  });
};

window.updateWarrantyFilter = function(checked) {
  const cards = document.querySelectorAll(".search-result-card");
  cards.forEach(card => {
    const isImporter = card.getAttribute("data-is-importer") === "true";
    if (checked && isImporter) {
      card.style.display = "none";
    } else {
      card.style.display = "flex";
    }
  });
};


const SHIPPING_RULES = {
  trendyol: [300, 40],
  hepsiburada: [300, 40],
  amazon: [0, 0],
  n11: [200, 35],
  supplementler: [250, 30],
  proteinocean: [250, 30],
  migros: [750, 50],
  "5mmigros": [750, 50],
  migrosjet: [750, 50],
  carrefoursa: [500, 45],
  carrefoursagurme: [500, 45]
};

function getShippingFee(store, subtotal) {
  if (subtotal <= 0) return 0;
  const rule = SHIPPING_RULES[store];
  if (!rule) return 0;
  const [limit, fee] = rule;
  if (subtotal < limit) return fee;
  return 0;
}


function renderBackendOptimization(result, mode) {
  const resultsDiv = document.getElementById("optimizerResults");
  if (!resultsDiv) return false;
  if (result?.available === false) {
    const missingNames = (result.missing_items || [])
      .map((item) => escapeHtml(item.name))
      .join(", ");
    resultsDiv.innerHTML = `
      <div class="optimizer-summary optimizer-unavailable">
        <span class="optimizer-kicker">DOĞRULANMIŞ MAĞAZA VERİSİ GEREKLİ</span>
        <h4>Market fiyatları karşılaştırılamadı</h4>
        <p>${escapeHtml(result.message || "Doğrulanmış mağaza fiyatı bulunamadı.")}</p>
        ${missingNames ? `<p><strong>Eksik:</strong> ${missingNames}</p>` : ""}
        <p class="optimizer-source-note">Almadan tahmini veya uydurma market fiyatı göstermez.</p>
      </div>
    `;
    return true;
  }
  if (!result?.single_store || !result?.split_basket) return false;

  const fallbackWarningHtml = result.distance_fallback_applied
    ? `<div style="font-size: 11px; color: var(--red); font-weight: 700; margin-bottom: 10px; background: rgba(196, 82, 67, 0.08); padding: 6px 10px; border-radius: 6px; border: 1px solid rgba(196, 82, 67, 0.2); display: flex; align-items: center; gap: 4px;">
         <i data-lucide="shield-alert" style="width:14px; height:14px;"></i> Limit dahilinde mağaza bulunamadı; en yakın mağaza gösteriliyor.
       </div>`
    : "";

  if (mode === "single") {
    const option = result.single_store;
    const distVal = result.store_distances ? result.store_distances[option.store] : undefined;
    const distanceText = distVal !== undefined && state.userLocation !== "default"
      ? `<span style="font-size: 11px; font-weight: 700; color: var(--muted); margin-left: 6px;">(${distVal >= 1 ? `${distVal.toLocaleString("tr-TR", { maximumFractionDigits: 1 })} km` : `${Math.round(distVal * 1000)} m`})</span>`
      : "";

    resultsDiv.innerHTML = `
      ${fallbackWarningHtml}
      <div class="optimizer-summary" style="padding: 16px; margin-bottom: 14px; border: 1.5px solid #16a34a; border-radius: 12px; background: rgba(22, 163, 74, 0.06);">
        <span class="optimizer-kicker" style="color: var(--green-ink); font-weight: 800; font-size: 11px; letter-spacing: 0.06em;">🏆 EN UCUZ TEK MARKET SEÇENEĞİ</span>
        <h4 style="color: var(--green-dark, #166534); font-size: 24px; font-weight: 800; margin: 4px 0;">${currency.format(option.total)}</h4>
        <p style="font-size: 13px; color: var(--ink);">Tüm sepeti <strong>${escapeHtml(storeDisplayName(option.store))}</strong>${distanceText} mağazasından alarak en pahalı seçeneğe göre <strong>${currency.format(option.savings)}</strong> tasarruf edersin.</p>
        ${option.shipping_fee > 0 ? (() => {
          const rule = SHIPPING_RULES[option.store];
          const remaining = rule ? Math.max(1, Math.ceil(rule[0] - option.subtotal)) : 0;
          return `
            <p style="font-size:11.5px; color:var(--red); font-weight:700; margin-top:6px;">+ Tahmini kargo: ${currency.format(option.shipping_fee)}</p>
            ${remaining > 0 ? `
              <div style="margin-top:8px; padding:8px 10px; border-radius:8px; background:rgba(245,158,11,0.1); border:1px solid rgba(245,158,11,0.3); display:flex; align-items:center; justify-content:space-between; gap:8px; flex-wrap:wrap;">
                <span style="font-size:11.5px; color:#92400e; font-weight:700;">📦 Kargo Bedava İpucu: ${currency.format(option.shipping_fee)} kargo ödemek yerine ${currency.format(remaining)} tutarında ürün ekleyerek kargoyu bedavaya getirebilirsin.</span>
                <button type="button" class="secondary-button" style="font-size:11px; padding:4px 9px; height:auto; border-radius:6px;" onclick="addShippingFillerToCart(${remaining})">+ Tamamlayıcı Ekle</button>
              </div>
            ` : ""}
          `;
        })() : (option.shipping_known
          ? `<p style="font-size:11.5px; color:var(--green-ink); font-weight:700; margin-top:6px;">✓ Bu tutarda kargo ücretsiz (tahmini)</p>`
          : `<p style="font-size:11.5px; color:var(--muted); font-weight:600; margin-top:6px;">Kargo / teslimat ücreti dahil değil — mağazada kontrol et.</p>`)}
      </div>
      <div class="opt-store-card" style="padding:14px; border:1px solid var(--line); border-radius:10px; background:var(--surface, #fff);">
        ${option.items.map(item => `
          <div class="opt-item-row" style="display: flex; justify-content: space-between; font-size: 13px; padding: 6px 0; border-bottom: 1px solid var(--line);">
            <span>${escapeHtml(item.name)}${item.quantity > 1 ? ` × ${item.quantity}` : ""}</span>
            <span class="opt-item-price" style="font-weight:800; color:var(--ink);">${currency.format(item.line_total)}</span>
          </div>
        `).join("")}
      </div>
    `;
    lucide.createIcons();
    return true;
  }

  const split = result.split_basket;
  resultsDiv.innerHTML = `
    ${fallbackWarningHtml}
    <div class="optimizer-summary" style="padding: 16px; margin-bottom: 14px; border: 1.5px solid #16a34a; border-radius: 12px; background: rgba(22, 163, 74, 0.06);">
      <span class="optimizer-kicker" style="color: var(--green-ink); font-weight: 800; font-size: 11px; letter-spacing: 0.06em;">⚡ BÖLÜNMÜŞ SEPET OPTİMİZASYONU</span>
      <h4 style="color: var(--green-dark, #166534); font-size: 24px; font-weight: 800; margin: 4px 0;">${currency.format(split.total)}</h4>
      <p style="font-size: 13px; color: var(--ink);">En ucuz tek mağazaya göre sepeti bölerek ek <strong>${currency.format(split.savings)}</strong> tasarruf edersin.</p>
    </div>
    <div class="optimizer-store-list" style="display: flex; flex-direction: column; gap: 12px;">
      ${split.stores.map(group => {
        const distVal = result.store_distances ? result.store_distances[group.store] : undefined;
        const distanceText = distVal !== undefined && state.userLocation !== "default"
          ? `<span style="font-size: 11px; font-weight: 700; color: var(--muted); margin-left: 6px;">(${distVal >= 1 ? `${distVal.toLocaleString("tr-TR", { maximumFractionDigits: 1 })} km` : `${Math.round(distVal * 1000)} m`})</span>`
          : "";
        return `
          <div class="opt-store-card" style="padding:14px; border: 1px solid var(--line); border-radius: 10px; background: var(--surface, #fff);">
            <div class="opt-store-header" style="display: flex; justify-content: space-between; border-bottom: 1px solid var(--line); padding-bottom: 8px; margin-bottom: 8px; font-weight: 800;">
              <span class="opt-store-name" style="color: var(--ink);">${escapeHtml(storeDisplayName(group.store))}${distanceText}</span>
              <span class="opt-store-total" style="color: var(--green-ink); font-weight: 800;">${currency.format(group.total)}</span>
            </div>
            ${group.shipping_fee > 0 ? `<p style="font-size:11.5px; color:var(--red); font-weight:700; margin-bottom:6px;">+ Tahmini kargo: ${currency.format(group.shipping_fee)}</p>` : (group.shipping_known ? `<p style="font-size:11.5px; color:var(--green-ink); font-weight:700; margin-bottom:6px;">✓ Bu tutarda kargo ücretsiz (tahmini)</p>` : `<p style="font-size:11.5px; color:var(--muted); font-weight:600; margin-bottom:6px;">Kargo ücreti dahil değil — mağazada kontrol et.</p>`)}
            ${group.items.map(item => `
              <div class="opt-item-row" style="display: flex; justify-content: space-between; font-size: 13px; padding: 5px 0;">
                <span>
                  ${escapeHtml(item.name)}${item.quantity > 1 ? ` × ${item.quantity}` : ""}
                  ${item.unit_analysis ? `<small style="display:block; font-size:10.5px; color:var(--muted);">${currency.format(item.unit_analysis.unit_price)} / ${escapeHtml(item.unit_analysis.unit)}</small>` : ""}
                </span>
                <span class="opt-item-price" style="font-weight:800; color:var(--ink);">${currency.format(item.line_total)}</span>
              </div>
            `).join("")}
          </div>
        `;
      }).join("")}
    </div>
  `;
  lucide.createIcons();
  return true;
}

window.addShippingFillerToCart = function(remainingAmount) {
  const fillerName = remainingAmount <= 60 ? "Barilla Spagetti Makarna 500 gr" : "Çaykur Rize Turist Çayı 500 gr";
  state.cart.push({
    id: "cart-" + Date.now(),
    name: fillerName,
    checked: false,
    quantity: 1,
    updated_at: new Date().toISOString(),
  });
  saveCartToLocalStorage();
  renderCart();
  if (state.sharedListId) syncSharedListWithServer();
  showToast(`Kargo tamamlayıcı eklendi: ${fillerName}`);
};

async function renderCart() {
  const listDiv = document.getElementById("cartItemsList");
  if (!listDiv) return;

  const statusContainer = document.getElementById("sharedListStatusContainer");
  if (statusContainer) {
    if (state.sharedListId) {
      statusContainer.innerHTML = `
        <div class="shared-list-badge" style="display:flex; justify-content:space-between; align-items:center; background: rgba(34, 197, 94, 0.1); border: 1px solid rgb(34, 197, 94); border-radius: 8px; padding: 10px 16px; margin-bottom: 20px; font-size: 13px; color: var(--ink);">
          <div style="display:flex; align-items:center; gap:8px; color: rgb(21, 128, 61);">
            <span style="width:8px; height:8px; border-radius:50%; background: rgb(34, 197, 94); display:inline-block; animation: pulse 1s infinite alternate;"></span>
            <strong>Canlı Ortak Liste Aktif</strong> (Kod: ${state.sharedListId})
          </div>
          <div style="display:flex; gap:10px;">
            <button type="button" class="text-button" onclick="shareCartList()" style="padding: 4px 8px; font-size: 12px; height: auto;">
              <i data-lucide="copy" style="width: 12px; height: 12px;"></i> Bağlantıyı Al
            </button>
            <button type="button" class="text-button btn-danger" onclick="leaveSharedList()" style="padding: 4px 8px; font-size: 12px; height: auto; color: var(--red);">
              <i data-lucide="log-out" style="width: 12px; height: 12px;"></i> Ayrıl
            </button>
          </div>
        </div>
      `;
    } else {
      statusContainer.innerHTML = "";
    }
  }

  // 1. Render items list
  if (state.cart.length === 0) {
    listDiv.innerHTML = `<p class="empty-text">Henüz ürün eklenmedi.</p>`;
  } else {
    listDiv.innerHTML = state.cart.map(item => `
      <div class="cart-item ${item.checked ? "checked" : ""}">
        <div class="cart-item-left">
          <input type="checkbox" ${item.checked ? "checked" : ""} onclick="toggleCartItem('${item.id}')">
          <span class="cart-item-name">${escapeHtml(item.name)}</span>
          <input
            class="cart-quantity"
            type="number"
            min="1"
            max="99"
            value="${Number.parseInt(item.quantity, 10) || 1}"
            aria-label="${escapeHtml(item.name)} adedi"
            onchange="updateCartQuantity('${item.id}', this.value)"
          >
        </div>
        <button class="cart-item-remove" onclick="removeCartItem('${item.id}')">
          <i data-lucide="trash-2" style="width: 16px; height: 16px;"></i>
        </button>
      </div>
    `).join("");
    lucide.createIcons();
  }


  // 3. Run and Render Optimization Results
  const resultsDiv = document.getElementById("optimizerResults");
  if (!resultsDiv) return;

  if (state.cart.length === 0) {
    resultsDiv.innerHTML = `<p class="empty-text">Listeye ürün ekleyerek karşılaştır.</p>`;
    return;
  }

  const uncheckedItems = state.cart.filter(item => !item.checked);
  if (uncheckedItems.length === 0) {
    resultsDiv.innerHTML = `<p class="empty-text">Tüm ürünler satın alınmış veya işaretlenmiş.</p>`;
    return;
  }

  if (navigator.onLine) {
    const overlay = document.getElementById("quantumScanOverlay");
    const progressText = document.getElementById("quantumScanProgress");

    // 1. Arayüzü anında güncelle (Zero-Blocking)
    if (overlay) overlay.style.display = "flex";
    if (progressText) {
      progressText.innerText = "Sepet analiz ediliyor…";
    }

    // 2. Kuantum tarama işlemini asenkron olarak bir sonraki frame'de başlat
    requestAnimationFrame(() => {
      setTimeout(async () => {
        const progressText = document.getElementById("quantumScanProgress");
        var t1 = setTimeout(() => { if (progressText) progressText.innerText = "Gerçek mağaza fiyatları taranıyor, birkaç saniye sürebilir…"; }, 600);

        const controller = new AbortController();
        // Backend, offers verisi olmayan ürünler için canlı arama yapıyor
        // (bkz. _live_offers_for_item) -- bu 45s'e kadar sürebilir, o yüzden
        // eski 6 saniyelik sınır çok kısa kalıyordu.
        const timeoutId = setTimeout(() => controller.abort(), 50000);

        try {
          const optimized = await api("/api/cart/optimize", {
            method: "POST",
            body: JSON.stringify({
              items: uncheckedItems.map(item => ({
                id: item.id,
                name: item.name,
                quantity: Number.parseInt(item.quantity, 10) || 1,
                offers: item.offers || null,
              })),
              location_name: state.userLocation !== "gps" ? state.userLocation : null,
              lat: state.userCoords ? state.userCoords.lat : null,
              lng: state.userCoords ? state.userCoords.lng : null,
              max_distance: state.maxDistance < 99999 ? state.maxDistance : null,
            }),
            signal: controller.signal
          });
          clearTimeout(timeoutId);
          if (renderBackendOptimization(optimized, state.optimizerMode)) {
            clearTimeout(t1);
            if (overlay) overlay.style.display = "none";
            return;
          }
          resultsDiv.innerHTML = `<p class="empty-text">Doğrulanmış mağaza fiyatı bulunamadı. Tahmini fiyat gösterilmedi.</p>`;
          clearTimeout(t1);
          if (overlay) overlay.style.display = "none";
          return;
        } catch (error) {
          clearTimeout(timeoutId);
          console.warn("Sepet optimizasyonu başarısız veya zaman aşımına uğradı:", error);
          resultsDiv.innerHTML = `<p class="empty-text">Canlı fiyat servisine şu an ulaşılamadı. Birkaç saniye sonra tekrar dene.</p>`;
        } finally {
          clearTimeout(t1);
          if (overlay) overlay.style.display = "none";
        }
      }, 0);
    });
    return;
  } else {
    resultsDiv.innerHTML = `<p class="empty-text">Market fiyatlarını karşılaştırmak için internet bağlantısı gerekiyor.</p>`;
    return;
  }

  if (state.optimizerMode === "single") {
    // Single Store Mode (Category-based Single Store Optimization):
    // Group unchecked items by category
    const catGroups = {};
    uncheckedItems.forEach(item => {
      const cat = getItemCategory(item.name);
      if (!catGroups[cat]) catGroups[cat] = [];
      catGroups[cat].push(item);
    });

    const categoryOptimizations = [];
    let grandTotal = 0;

    Object.entries(catGroups).forEach(([cat, items]) => {
      const stores = CATEGORY_STORES[cat] || CATEGORY_STORES.grocery;
      const storeTotals = [];

      stores.forEach(store => {
        let subtotal = 0;
        const breakdowns = [];
        items.forEach(item => {
          const prices = getPricesForOptimizerItem(item.name);
          const price = prices[store] || prices[stores[0]] || 50.00;
          subtotal += price;
          breakdowns.push({ name: item.name, price });
        });

        // Apply shipping rules
        const shippingFee = getShippingFee(store, subtotal);
        subtotal += shippingFee;

        storeTotals.push({ store, subtotal, breakdowns, shippingFee });
      });

      storeTotals.sort((a, b) => a.subtotal - b.subtotal);
      categoryOptimizations.push({
        category: cat,
        best: storeTotals[0],
        options: storeTotals
      });
      grandTotal += storeTotals[0].subtotal;
    });

    // Translate category labels
    const catLabels = {
      grocery: "Gıda & Market",
      electronics: "Elektronik",
      fashion: "Giyim & Moda",
      cosmetics: "Kozmetik & Kişisel Bakım",
      supplement: "Sporcu Takviyeleri",
      health: "Sağlık & Optik & Anne-Bebek",
      home: "Ev Yaşam & Yapı Market"
    };

    resultsDiv.innerHTML = `
      <div style="padding: 14px; background: rgba(40,122,80,0.06); border: 1px solid var(--green); border-radius: 8px; margin-bottom: 14px;">
        <span style="font-size: 11px; font-weight: 800; color: var(--green-ink);">KATEGORİ BAZLI EN AVANTAJLI SEÇENEK</span>
        <h4 style="font-family: 'Manrope', sans-serif; font-size: 22px; font-weight: 800; margin: 4px 0 0 0; color: var(--green-dark);">
          ${currency.format(grandTotal)}
        </h4>
        <div style="font-size: 13px; margin-top: 6px; color: var(--ink);">
          Kategorileri en ucuz tekil mağazalarından alarak toplam <strong>${currency.format(grandTotal)}</strong> ödersin.
        </div>
      </div>

      <div style="display: flex; flex-direction: column; gap: 14px;">
        ${categoryOptimizations.map(opt => `
          <div style="background: var(--bg-card); border: 1px solid var(--line); border-radius: 8px; padding: 12px;">
            <div style="display: flex; justify-content: space-between; align-items: center; margin-bottom: 8px;">
              <span style="font-weight: 800; font-size: 13px; color: var(--green-dark);">${catLabels[opt.category] || opt.category.toUpperCase()}</span>
              <span style="font-size: 12px; font-weight: 700; background: rgba(40,122,80,0.1); color: var(--green-dark); padding: 2px 6px; border-radius: 4px;">
                ${opt.best.store.toUpperCase()}: ${currency.format(opt.best.subtotal)}
              </span>
            </div>
            ${opt.best.couponDiscount > 0 ? `<div style="font-size:11px; color:var(--green-ink); font-weight:600; margin-bottom:6px;">-${opt.best.couponDiscount} TL Kupon Uygulandı</div>` : ""}
            <div style="display: flex; flex-direction: column; gap: 4px; border-top: 1px solid var(--line); padding-top: 6px;">
              ${opt.best.breakdowns.map(b => `
                <div class="opt-item-row" style="font-size: 12px;">
                  <span>${escapeHtml(b.name)}</span>
                  <span class="opt-item-price">${currency.format(b.price)}</span>
                </div>
              `).join("")}
            </div>

            <div style="margin-top: 8px; font-size: 11px; color: var(--ink-light); display: flex; gap: 6px; flex-wrap: wrap;">
              <span>Alternatifler:</span>
              ${opt.options.slice(1, 4).map(o => `
                <span style="background: var(--bg-app); padding: 1px 4px; border-radius: 3px;">
                  ${o.store}: ${currency.format(o.subtotal)}
                </span>
              `).join("")}
            </div>
          </div>
        `).join("")}
      </div>
    `;
  } else {
    // Split Store Optimizer:
    const splitItems = [];

    uncheckedItems.forEach(item => {
      const cat = getItemCategory(item.name);
      const stores = CATEGORY_STORES[cat] || CATEGORY_STORES.grocery;
      const prices = getPricesForOptimizerItem(item.name);

      let cheapestStore = stores[0];
      let cheapestPrice = Infinity;

      stores.forEach(store => {
        const price = prices[store];
        if (price !== undefined && price < cheapestPrice) {
          cheapestPrice = price;
          cheapestStore = store;
        }
      });

      splitItems.push({
        name: item.name,
        store: cheapestStore,
        price: cheapestPrice,
        category: cat
      });
    });

    const grouped = {};
    splitItems.forEach(si => {
      if (!grouped[si.store]) grouped[si.store] = { total: 0, items: [] };
      grouped[si.store].items.push(si);
      grouped[si.store].total += si.price;
    });

    let absoluteTotal = 0;
    let totalShippingCost = 0;
    Object.keys(grouped).forEach(store => {
      const shippingFee = getShippingFee(store, grouped[store].total);
      grouped[store].total += shippingFee;
      totalShippingCost += shippingFee;
      absoluteTotal += grouped[store].total;
    });

    // Calculate best single category sum to find split benefit
    let catTotalsSum = 0;
    const catGroups = {};
    uncheckedItems.forEach(item => {
      const cat = getItemCategory(item.name);
      if (!catGroups[cat]) catGroups[cat] = [];
      catGroups[cat].push(item);
    });

    Object.entries(catGroups).forEach(([cat, items]) => {
      const stores = CATEGORY_STORES[cat] || CATEGORY_STORES.grocery;
      const storeSums = [];
      stores.forEach(store => {
        let sum = 0;
        items.forEach(item => {
          const prices = getPricesForOptimizerItem(item.name);
          sum += prices[store] || prices[stores[0]] || 50.00;
        });
        const shippingFee = getShippingFee(store, sum);
        sum += shippingFee;
        storeSums.push(sum);
      });
      catTotalsSum += Math.min(...storeSums);
    });

    const splitBenefit = Math.max(0, catTotalsSum - absoluteTotal);

    resultsDiv.innerHTML = `
      <div style="padding: 14px; background: rgba(40,122,80,0.06); border: 1px solid var(--green); border-radius: 8px; margin-bottom: 14px;">
        <span style="font-size: 11px; font-weight: 800; color: var(--green-ink);">BÖLÜNMÜŞ SEPET EN İYİ DEĞER</span>
        <h4 style="font-family: 'Manrope', sans-serif; font-size: 22px; font-weight: 800; margin: 4px 0 0 0; color: var(--green-dark);">
          ${currency.format(absoluteTotal)}
        </h4>
        <div style="font-size: 13px; margin-top: 6px; color: var(--ink);">
          En iyi tekil mağaza toplamına kıyasla sepeti bölerek ek olarak <strong>${currency.format(splitBenefit)}</strong> kâr ediyorsunuz.
        </div>
      </div>

      <div style="display: flex; flex-direction: column; gap: 10px;">
        ${Object.entries(grouped).map(([store, data]) => `
          <div class="opt-store-card">
            <div class="opt-store-header">
              <span class="opt-store-name" style="color: var(--green-dark);">${escapeHtml(store.toUpperCase())} Mağazasından Alınacaklar</span>
              <span class="opt-store-total">${currency.format(data.total)}</span>
            </div>
            <div style="border-top: 1px solid var(--line); padding-top: 6px;">
              ${data.items.map(item => `
                <div class="opt-item-row">
                  <span>${escapeHtml(item.name)}</span>
                  <span class="opt-item-price">${currency.format(item.price)}</span>
                </div>
              `).join("")}
            </div>
          </div>
        `).join("")}
      </div>
    `;
  }
}


/* COLLABORATIVE REAL-TIME SHARING POLING */
function showShareLinkDialog(shareUrl) {
  const dialog = document.getElementById("productDialog");
  const content = document.getElementById("dialogContent");
  if (!dialog || !content) return;

  content.innerHTML = `
    <div class="dialog-body auth-dialog">
      <p class="eyebrow">ORTAK LİSTE</p>
      <h2>Ailenizle Birlikte Düzenleyin.</h2>
      <p class="auth-copy" style="margin-bottom: 16px; font-size: 13px; color: var(--ink-light);">Aşağıdaki bağlantıyı kopyalayarak ailenize veya arkadaşlarınıza gönderin. Herkes listeye eş zamanlı ürün ekleyip silebilir!</p>
      <div class="manual-fields">
        <label class="manual-field">
          <span>Paylaşım Linki</span>
          <input id="shareListUrlInput" type="text" value="${escapeHtml(shareUrl)}" readonly style="width: 100%; min-height: 44px; padding: 0 12px; border: 1px solid var(--line); border-radius: 6px; background: var(--bg-hover); font-family: inherit; font-size: 14px; color: var(--ink);">
        </label>
      </div>
      <div class="dialog-actions" style="margin-top: 20px;">
        <button class="secondary-button" type="button" onclick="closeDialog()">Kapat</button>
        <button class="primary-button" type="button" onclick="copyShareLinkInput()">
          <i data-lucide="copy"></i>
          Linki Kopyala
        </button>
      </div>
    </div>
  `;
  dialog.showModal();
  lucide.createIcons();
}

window.copyShareLinkInput = function() {
  const input = document.getElementById("shareListUrlInput");
  if (input) {
    input.select();
    input.setSelectionRange(0, 99999); // Mobil için
    try {
      document.execCommand("copy");
      showToast("Bağlantı kopyalandı!");
    } catch (err) {
      showToast("Bağlantı kopyalanamadı, lütfen elle kopyalayın.");
    }
  }
};

function leaveSharedList() {
  if (confirm("Ortak listeden ayrılmak istediğine emin misin? Kendi yerel sepetine geri döneceksin.")) {
    if (pollingInterval) {
      clearInterval(pollingInterval);
      pollingInterval = null;
    }
    state.sharedListId = null;
    state.sharedListVersion = 0;

    // Remove query parameter from URL without page reload
    const url = new URL(window.location.href);
    url.searchParams.delete("list");
    window.history.replaceState({}, document.title, url.toString());

    // Load cart back from local storage
    state.cart = JSON.parse(localStorage.getItem("almadan_cart") || "[]");
    renderCart();
    showToast("Ortak listeden ayrılındı. Yerel sepetine geçildi.");
  }
}

async function shareCartList() {
  if (state.cart.length === 0) {
    showToast("Sepetin boş, paylaşmak için önce ürün ekle.");
    return;
  }

  showToast("Paylaşım linki hazırlanıyor…");
  try {
    const res = await api("/api/lists", {
      method: "POST",
      body: JSON.stringify({ items: state.cart })
    });

    state.sharedListId = res.id;
    state.sharedListVersion = res.version || 1;
    const shareUrl = `${window.location.origin}/?list=${res.id}`;

    // Attempt automatic clipboard copy
    let copied = false;
    if (navigator.clipboard && navigator.clipboard.writeText) {
      try {
        await navigator.clipboard.writeText(shareUrl);
        copied = true;
      } catch (e) {
        console.warn("Navigator clipboard failed, falling back", e);
      }
    }

    // Show copy result toast if auto-copied
    if (copied) {
      showToast("Bağlantı panoya kopyalandı!");
    }

    // Always open share dialog so user can see the link and copy manually if needed
    showShareLinkDialog(shareUrl);
    renderCart(); // Update UI to show active status

    // Start Polling loop if not active
    startPolling();
  } catch (error) {
    showToast(error.message);
  }
}

async function checkSharedListUrl() {
  const params = new URLSearchParams(window.location.search);
  const listId = params.get("list");
  if (listId) {
    state.sharedListId = listId;
    showToast("Ortak aile listesi yüklendi. Canlı senkronizasyon aktif!");

    try {
      const res = await api(`/api/lists/${listId}`);
      state.cart = res.items || [];
      state.sharedListVersion = res.version || 1;
      saveCartToLocalStorage();
      switchView("cart");
      renderCart(); // Make sure cart items are instantly drawn on screen!

      startPolling();
    } catch (error) {
      showToast("Paylaşılan liste yüklenemedi: " + error.message);
    }
  }
}

async function checkInitialSearchQuery() {
  const params = new URLSearchParams(window.location.search);

  // PWA Web Share Target API: Trendyol/Hepsiburada/Amazon "Paylaş -> Almadan"
  const sharedUrlParam = (params.get("url") || "").trim();
  const sharedTextParam = (params.get("text") || "").trim();
  const sharedTitleParam = (params.get("title") || "").trim();
  const combinedShare = `${sharedUrlParam} ${sharedTextParam}`.trim();
  const extractedUrlMatch = combinedShare.match(/https?:\/\/[^\s"'<>]+/i);

  if (extractedUrlMatch) {
    const sharedProductUrl = extractedUrlMatch[0];
    const input = document.getElementById("productUrl");
    if (input) input.value = sharedProductUrl;
    window.setTimeout(() => {
      if (typeof parseProduct === "function") {
        parseProduct({ preventDefault() {}, target: document.getElementById("urlForm") });
      }
    }, 200);
    return;
  }

  const query = (params.get("q") || sharedTitleParam || sharedTextParam || "").trim();
  if (!query) return;

  const isFromNegiysem =
    params.get("utm_source") === "negiysem" ||
    params.get("source") === "negiysem" ||
    Boolean(params.get("cat"));

  if (isFromNegiysem) {
    window._negiysemContext = {
      cat: params.get("cat") || "ust",
      color: params.get("color") || "siyah",
      thickness: params.get("thickness") || "orta",
      waterproof: params.get("waterproof") === "1" ? "1" : "0",
    };
  }

  const input = document.getElementById("productUrl");
  if (input) input.value = query;

  const shouldAutoSearch =
    params.get("auto") === "1" ||
    window.location.pathname === "/ara" ||
    isFromNegiysem;

  if (shouldAutoSearch) {
    const searchOpts = {
      category: params.get("category") || undefined,
      sort: params.get("sort") || undefined,
      min_price: params.get("min_price") || undefined,
      max_price: params.get("max_price") || undefined,
      skip: params.get("skip") === "1",
    };
    window.setTimeout(() => {
      runTextProductSearch(query, searchOpts).catch((error) => {
        console.warn("İlk SEO araması başlatılamadı:", error.message);
        showSearchError(query, error);
      });
    }, 250);
  }
}

async function syncSharedListWithServer() {
  if (!state.sharedListId) return;
  const payload = {
    items: state.cart,
    base_version: state.sharedListVersion,
  };
  if (!navigator.onLine) {
    localStorage.setItem("almadan_pending_shared_sync", JSON.stringify({
      listId: state.sharedListId,
      payload,
    }));
    return;
  }
  try {
    const res = await api(`/api/lists/${state.sharedListId}`, {
      method: "PUT",
      body: JSON.stringify(payload)
    });
    state.cart = res.items || state.cart;
    state.sharedListVersion = res.version || state.sharedListVersion + 1;
    saveCartToLocalStorage();
    localStorage.removeItem("almadan_pending_shared_sync");
  } catch (error) {
    console.error("Ortak liste sunucuyla eşitlenemedi:", error.message);
    localStorage.setItem("almadan_pending_shared_sync", JSON.stringify({
      listId: state.sharedListId,
      payload,
    }));
  }
}

async function flushPendingSharedSync() {
  const pending = JSON.parse(localStorage.getItem("almadan_pending_shared_sync") || "null");
  if (!pending || !navigator.onLine) return;
  state.sharedListId = pending.listId || state.sharedListId;
  try {
    const res = await api(`/api/lists/${pending.listId}`, {
      method: "PUT",
      body: JSON.stringify(pending.payload),
    });
    state.cart = res.items || state.cart;
    state.sharedListVersion = res.version || state.sharedListVersion;
    saveCartToLocalStorage();
    localStorage.removeItem("almadan_pending_shared_sync");
    renderCart();
    showToast("Çevrimdışı liste değişiklikleri eşitlendi.");
  } catch (error) {
    console.warn("Bekleyen ortak liste eşitlenemedi:", error.message);
  }
}

let pollingInterval = null;

function startPolling() {
  if (pollingInterval) clearInterval(pollingInterval);
  pollingInterval = setInterval(async () => {
    if (!state.sharedListId || state.activeView !== "cart") return;
    try {
      const res = await api(`/api/lists/${state.sharedListId}`);
      state.sharedListVersion = res.version || state.sharedListVersion;
      // Simple compare to prevent unnecessary redraws
      if (JSON.stringify(res.items) !== JSON.stringify(state.cart)) {
        state.cart = res.items || [];
        saveCartToLocalStorage();
        renderCart();
      }
    } catch (error) {
      console.warn("Canlı veri eşitleme başarısız:", error.message);
    }
  }, 5000);
}


/* WEB SPEECH API VOICE DICTATION */
function startVoiceSearch() {
  const SpeechRecognition = window.SpeechRecognition || window.webkitSpeechRecognition;
  if (!SpeechRecognition) {
    showToast("Tarayıcınız ses tanımayı desteklemiyor.");
    return;
  }

  const recognition = new SpeechRecognition();
  recognition.lang = "tr-TR";
  recognition.interimResults = false;
  recognition.maxAlternatives = 1;

  const micBtn = document.getElementById("micButton");
  if (micBtn) micBtn.classList.add("recording");
  showToast("Dinleniyor... Ürün adını söyleyin.");

  recognition.start();

  recognition.onresult = (event) => {
    const result = event.results[0][0].transcript;
    const input = document.getElementById("productUrl");
    if (input) input.value = result;
    showToast(`Tanımlandı: "${escapeHtml(result)}"`);
    // Automatically submit search
    document.getElementById("urlForm")?.dispatchEvent(new Event("submit"));
  };

  recognition.onerror = (event) => {
    showToast("Ses tanınamadı. Lütfen tekrar dene.");
  };

  recognition.onend = () => {
    if (micBtn) micBtn.classList.remove("recording");
  };
}


/* KATEGORİ DEĞİŞİMİ VE AI CİLT ANALİZİ LOGIC */
let currentSkinType = null; // light, medium, dark

function handleCategoryChange() {}

/* EN YAKIN MAĞAZA VE EBAT SEÇİMİ BİLEŞENLERİ */
const genericProductSizes = {
  "süt": ["200 ml", "1 L", "2 L"],
  "yağ": ["1 L", "2 L", "5 L"],
  "ayçiçek yağı": ["1 L", "2 L", "5 L"],
  "zeytinyağı": ["1 L", "2 L", "5 L"],
  "sıvı yağ": ["1 L", "2 L", "5 L"],
  "salça": ["400 gr", "830 gr", "1.5 kg", "5 kg"],
  "domates salçası": ["400 gr", "830 gr", "1.5 kg", "5 kg"],
  "biber salçası": ["400 gr", "830 gr", "1.5 kg", "5 kg"],
  "yoğurt": ["500 gr", "1 kg", "2 kg", "3 kg"],
  "peynir": ["500 gr", "700 gr", "1 kg"],
  "süzme peynir": ["500 gr", "700 gr", "1 kg"],
  "kaşar peyniri": ["500 gr", "700 gr", "1 kg"],
  "un": ["1 kg", "2 kg", "5 kg"],
  "şeker": ["1 kg", "3 kg", "5 kg"],
  "çay": ["500 gr", "1 kg"],
  "yumurta": ["10'lu", "15'li", "30'lu"]
};

function getLocalStoreDistance() {
  // 5 ilçelik sabit tablo ve uydurma şube mesafesi kaldırıldı (#56 + Faz 4):
  // Bölge tercihi Türkiye geneli 81 il/ilçe seçicisi ve tarayıcı/IP tespiti ile yönetilir.
  return null;
}

async function detectTrUserLocation() {
  const btn = document.getElementById("trDetectLocationBtn");
  const provSel = document.getElementById("trProvinceSelect");
  const summaryEl = document.getElementById("trLocationSummary");
  if (btn) btn.textContent = "Konum tespit ediliyor…";

  const applyDetected = (province) => {
    if (!province || !provSel) return false;
    provSel.value = province;
    provSel.dispatchEvent(new Event("change"));
    if (summaryEl) summaryEl.textContent = province;
    showToast(`Bölgen ${province} olarak ayarlandı.`);
    return true;
  };

  try {
    // 1. Önce tarayıcı Geolocation dene
    const coords = await new Promise((resolve) => {
      if (!navigator.geolocation) return resolve(null);
      navigator.geolocation.getCurrentPosition(
        (pos) => resolve({ lat: pos.coords.latitude, lon: pos.coords.longitude }),
        () => resolve(null),
        { timeout: 5000, maximumAge: 600000 }
      );
    });
    const endpoint = coords
      ? `/api/v1/locations/detect?lat=${encodeURIComponent(coords.lat)}&lon=${encodeURIComponent(coords.lon)}`
      : "/api/v1/locations/detect";
    const res = await fetch(endpoint);
    if (res.ok) {
      const data = await res.json();
      if (data.detected && applyDetected(data.province)) {
        return;
      }
    }
    showToast("Konum otomatik tespit edilemedi, yukarıdan il/ilçe seçebilirsin.");
  } catch {
    showToast("Konum tespit edilemedi, yukarıdan il/ilçe seçebilirsin.");
  } finally {
    if (btn) btn.textContent = "📍 Konumumu Bul";
  }
}
window.detectTrUserLocation = detectTrUserLocation;

function showSizeSelectorDialog(itemName) {
  const dialog = document.getElementById("sizeSelectorDialog");
  const content = document.getElementById("sizeSelectorContent");
  if (!dialog || !content) return;

  const lowerName = itemName.trim().toLowerCase();
  let matchKey = Object.keys(genericProductSizes).find(key => lowerName === key || lowerName.includes(key));
  const sizes = matchKey ? genericProductSizes[matchKey] : ["1 L", "1 kg", "500 gr"];

  content.innerHTML = `
    <h3 style="margin-bottom: 12px; font-weight: 700; color: var(--ink);">Ebat/Miktar Seç</h3>
    <p style="color: var(--muted); font-size: 13px; margin-bottom: 16px;">
      "${escapeHtml(itemName)}" için daha doğru birim fiyat karşılaştırması yapabilmemiz için bir ebat seç:
    </p>

    <div style="display: flex; flex-wrap: wrap; gap: 8px; margin-bottom: 16px;">
      ${sizes.map(sz => `
        <button type="button" class="secondary-button" style="padding: 8px 16px; border-radius: 20px; font-size: 13px; font-weight: 700; height: auto;" onclick="addGenericCartItemWithSize(${inlineJsArg(itemName)}, ${inlineJsArg(sz)})">
          ${escapeHtml(sz)}
        </button>
      `).join("")}
    </div>

    <div style="border-top: 1px solid var(--line); padding-top: 16px; margin-bottom: 16px;">
      <label style="display: block; font-size: 12px; font-weight: 700; margin-bottom: 6px; color: var(--muted);">Özel Ebat Gir:</label>
      <div style="display: flex; gap: 8px;">
        <input type="text" id="customSizeInput" placeholder="Örn: 1.5 L, 800 gr, 250 ml" style="flex: 1; padding: 8px 12px; border: 1px solid var(--line); border-radius: 8px; font-size: 13px;">
        <button type="button" class="primary-button" style="width: auto; height: auto; padding: 8px 16px;" onclick="addGenericCartItemWithCustomSize(${inlineJsArg(itemName)})">Ekle</button>
      </div>
    </div>

    <div style="display: flex; gap: 8px;">
      <button type="button" class="text-button" style="flex: 1; text-align: center; color: var(--muted);" onclick="addGenericCartItemWithoutSize(${inlineJsArg(itemName)})">
        Belirtmeden Ekle
      </button>
      <button type="button" class="text-button" style="flex: 1; text-align: center; color: var(--red);" onclick="closeSizeSelectorDialog()">
        İptal
      </button>
    </div>
  `;

  if (!dialog.open) dialog.showModal();
}

function closeSizeSelectorDialog() {
  const dialog = document.getElementById("sizeSelectorDialog");
  if (dialog && dialog.open) dialog.close();
}

function addGenericCartItemWithSize(name, size) {
  const finalName = `${name} ${size}`;
  const newItem = {
    id: "cart-" + Date.now(),
    name: finalName,
    checked: false,
    quantity: 1,
    updated_at: new Date().toISOString(),
  };
  state.cart.push(newItem);
  saveCartToLocalStorage();
  renderCart();
  closeSizeSelectorDialog();
  if (state.sharedListId) syncSharedListWithServer();
}

function addGenericCartItemWithCustomSize(name) {
  const input = document.getElementById("customSizeInput");
  const size = input ? input.value.trim() : "";
  if (!size) return;
  addGenericCartItemWithSize(name, size);
}

function addGenericCartItemWithoutSize(name) {
  const newItem = {
    id: "cart-" + Date.now(),
    name: name,
    checked: false,
    quantity: 1,
    updated_at: new Date().toISOString(),
  };
  state.cart.push(newItem);
  saveCartToLocalStorage();
  renderCart();
  closeSizeSelectorDialog();
  if (state.sharedListId) syncSharedListWithServer();
}

// Konum özelliği kaldırıldı (sabit tablo + MD5 ile uydurulan şube mesafeleri,
// bkz. audit #56/#85): konum izni istenmez, koordinat gönderilmez/saklanmaz.
// Eski çağrılar kırılmasın diye işlevler etkisiz bırakıldı.
function updateGpsStatusUI() {}

window.triggerGpsActivation = function() {};

async function updateUserLocation(val) {
  state.userLocation = "default";
  state.userCoords = null;
}

function updateMaxDistance(val) {
  state.maxDistance = Number(val);
  renderCart();
}

function toggleSupportedStores() {
  const toggleBtn = document.querySelector(".supported-stores-toggle");
  const panel = document.getElementById("supportedStoresPanel");
  if (!panel || !toggleBtn) return;

  const isOpen = panel.classList.toggle("open");
  toggleBtn.classList.toggle("active", isOpen);
}
window.toggleSupportedStores = toggleSupportedStores;

// ============================================================================
// ANTIGRAVITE & KUANTUM DİNAMİK ARAKAYNAK VE KONTROLCÜLERİ
// ============================================================================

// 1. Global Süzülme Kontrolcüsü (Global Bobbing Controller)
window.bobbingElements = [];
window.bobbingTime = 0;
window.globalBobbingActive = false;

window.registerForBobbing = function(element) {
  if (element && !window.bobbingElements.includes(element)) {
    window.bobbingElements.push(element);
  }
};

window.unregisterForBobbing = function(element) {
  window.bobbingElements = window.bobbingElements.filter(el => el !== element);
};

window.startGlobalBobbingController = function() {
  if (window.globalBobbingActive) return;
  window.globalBobbingActive = true;

  function step() {
    window.bobbingTime += 0.025; // Süzülme hızı
    const offset = Math.sin(window.bobbingTime) * 6; // +/- 6px salınım

    // Geçersiz/silinmiş DOM elemanlarını temizle
    window.bobbingElements = window.bobbingElements.filter(el => document.body.contains(el));

    window.bobbingElements.forEach(el => {
      // Senkronize dikey süzülme uyguluyoruz
      el.style.transform = `translateY(${offset}px)`;
    });

    requestAnimationFrame(step);
  }
  requestAnimationFrame(step);
};

// 2. Makyaj Prova Küresi Uçuş Animasyonu (Antigravity Drift)

/* ── Mağaza Bültenleri ───────────────────────────────────────────────────── */

const storeFollowState  = {};
const storeFollowerCounts = {};

function getStoreColor(slug) {
  let hash = 0;
  for (let i = 0; i < slug.length; i++) {
    hash = slug.charCodeAt(i) + ((hash << 5) - hash);
  }
  const hue = Math.abs(hash) % 360;
  return `hsl(${hue}, 75%, 45%)`;
}

async function loadStores() {
  const list = document.getElementById("storeList");
  if (!list) return;
  renderSkeletonCards(list, 6);
  try {
    const data   = await api("/api/stores", { timeoutMs: 15000 });
    const stores = data.stores || data;

    if (!stores.length) { list.innerHTML = `<p class="empty-state">Henüz mağaza eklenmemiş.</p>`; return; }

    stores.forEach(s => {
      storeFollowState[s.slug]    = s.followed;
      storeFollowerCounts[s.slug] = s.follower_count || 0;
    });

    let html = "";

    const followed = stores.filter(s => s.followed);
    if (followed.length) {
      html += `<div class="store-section-title">⭐ Takip Ettiklerim</div><div class="store-grid">`;
      html += followed.map(s => renderStoreCard(s)).join("");
      html += `</div>`;
    }

    const groups = {};
    stores.forEach(s => (groups[s.category] = groups[s.category] || []).push(s));
    const CAT_LABELS = { market: "Marketler", tech: "Teknoloji", beauty: "Kozmetik & Kişisel Bakım", fashion: "Giyim & Moda", health: "Sağlık & Optik", home: "Ev & Yaşam", online: "Pazaryeri" };
    html += `<div class="store-section-title" style="margin-top:${followed.length ? "24px" : "0"}">🏪 Tüm Mağazalar</div>`;
    ["market", "tech", "beauty", "fashion", "health", "home", "online"].forEach(cat => {
      if (!groups[cat]?.length) return;
      html += `<div class="store-section-title" style="font-size:11px;margin-top:12px;">${CAT_LABELS[cat] || cat}</div><div class="store-grid">`;
      html += groups[cat].map(s => renderStoreCard(s)).join("");
      html += `</div>`;
    });
    list.innerHTML = html;
    loadStoreRequestBoard();
  } catch {
    renderAsyncErrorBox(list, "Mağaza bültenleri şu anda yüklenemedi.", "loadStores()");
    loadStoreRequestBoard();
  }
}

/* ── #101: Fırsatı / Tasarrufu Paylaş PNG Kart Üretici ───────────────────── */
async function _renderAndSharePngCard({ eyebrow, title, priceText, subText, footerNote }) {
  const canvas = document.createElement("canvas");
  canvas.width = 1080;
  canvas.height = 1080;
  const ctx = canvas.getContext("2d");
  if (!ctx) { showToast("Tarayıcı görsel oluşturmayı desteklemiyor."); return; }

  // Arka plan: koyu zümrüt gradyan
  const grad = ctx.createLinearGradient(0, 0, 1080, 1080);
  grad.addColorStop(0, "#0f2419");
  grad.addColorStop(1, "#1e5638");
  ctx.fillStyle = grad;
  ctx.fillRect(0, 0, 1080, 1080);

  // İç kart
  ctx.fillStyle = "rgba(255,255,255,0.07)";
  ctx.fillRect(72, 90, 936, 900);
  ctx.strokeStyle = "rgba(200,217,74,0.45)";
  ctx.lineWidth = 3;
  ctx.strokeRect(72, 90, 936, 900);

  // Marka üst satır
  ctx.fillStyle = "#c8d94a";
  ctx.font = "bold 30px sans-serif";
  ctx.fillText(String(eyebrow || "ALMADAN FIRSAT KARTI").toUpperCase(), 120, 178);

  // Ürün başlığı (satır sarma)
  ctx.fillStyle = "#ffffff";
  ctx.font = "bold 46px sans-serif";
  const words = String(title || "Fırsat Ürünü").split(/\s+/);
  let line = "";
  let y = 290;
  let linesDrawn = 0;
  for (const w of words) {
    const test = line ? `${line} ${w}` : w;
    if (ctx.measureText(test).width > 820 && line) {
      ctx.fillText(line, 120, y);
      line = w;
      y += 62;
      linesDrawn += 1;
      if (linesDrawn >= 4) break;
    } else {
      line = test;
    }
  }
  if (line && linesDrawn < 4) ctx.fillText(line, 120, y);

  // Büyük fiyat
  ctx.fillStyle = "#c8d94a";
  ctx.font = "bold 96px sans-serif";
  ctx.fillText(String(priceText || ""), 120, 680);

  // Alt bilgi
  ctx.fillStyle = "#e2e8f0";
  ctx.font = "600 32px sans-serif";
  ctx.fillText(String(subText || "").slice(0, 56), 120, 760);

  // Alt marka imzası
  ctx.fillStyle = "rgba(255,255,255,0.75)";
  ctx.font = "bold 28px sans-serif";
  ctx.fillText(footerNote || "almadan.app · Satın almadan önce gerçek fiyatı gör", 120, 920);

  const blob = await new Promise((resolve) => canvas.toBlob(resolve, "image/png"));
  if (!blob) { showToast("Görsel oluşturulamadı."); return; }

  const file = new File([blob], "almadan-firsat.png", { type: "image/png" });
  if (navigator.canShare && navigator.canShare({ files: [file] })) {
    try {
      await navigator.share({ title: title || "Almadan Fırsatı", text: `${title} — ${priceText}`, files: [file] });
      return;
    } catch {}
  }
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = "almadan-firsat.png";
  document.body.appendChild(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 5000);
  showToast("Fırsat kartı PNG olarak indirildi!");
}

window.shareDealAsPngCard = function(index) {
  const item = (state.searchResults || [])[index];
  if (!item) return;
  const store = storeDisplayName(item.source || "");
  const orig = item.original_price && item.original_price > item.price
    ? `Eski fiyat: ${currency.format(item.original_price)} · `
    : "";
  _renderAndSharePngCard({
    eyebrow: `ALMADAN · ${store}`,
    title: item.title || "Ürün",
    priceText: currency.format(Number(item.price || 0)),
    subText: `${orig}${store} üzerinden bulundu`,
  });
};

window.shareSavingsAsPngCard = function() {
  const totalText = document.getElementById("totalSavings")?.textContent || "0 TL";
  const tracked = document.getElementById("trackedStat")?.textContent || "0";
  _renderAndSharePngCard({
    eyebrow: "ALMADAN TASARRUF ÖZETİ",
    title: `${tracked} üründe yakalanan toplam fiyat farkı`,
    priceText: totalText,
    subText: "Fiyat takibi ve çoklu mağaza karşılaştırmasıyla",
  });
};

/* ── #105: Kişisel Enflasyonum Bileşeni ──────────────────────────────────── */
async function loadPersonalInflation() {
  const summaryEl = document.getElementById("personalInflationSummary");
  const badgeEl = document.getElementById("personalInflationBadge");
  const itemsEl = document.getElementById("personalInflationItems");
  if (!summaryEl || !badgeEl) return;
  try {
    const data = await api("/api/v1/receipts/personal-inflation", { timeoutMs: 10000 });
    summaryEl.textContent = data.message || "";
    if (!data.ready) {
      badgeEl.textContent = "Veri bekleniyor";
      if (itemsEl) itemsEl.innerHTML = "";
      return;
    }
    const pct = Number(data.overall_change_pct || 0);
    badgeEl.textContent = `%${pct > 0 ? "+" : ""}${pct.toFixed(1)}`;
    badgeEl.style.color = pct > 0 ? "var(--danger-ink, #b91c1c)" : "var(--green-ink, #287a50)";
    if (itemsEl) {
      itemsEl.innerHTML = (data.items || []).slice(0, 6).map(it => `
        <div style="padding:10px;border:1px solid var(--border);border-radius:8px;background:var(--bg);">
          <div style="font-size:12px;font-weight:700;color:var(--ink);">${escapeHtml(it.title)}</div>
          <div style="font-size:11.5px;color:var(--ink-2);margin-top:4px;">${currency.format(it.first_price)} → <strong>${currency.format(it.latest_price)}</strong> (${it.change_pct > 0 ? "+" : ""}%${it.change_pct})</div>
        </div>
      `).join("");
    }
  } catch {}
}

/* ── #106: Mağaza İstek Panosu ───────────────────────────────────────────── */
async function loadStoreRequestBoard() {
  const listEl = document.getElementById("storeRequestList");
  if (!listEl) return;
  try {
    const res = await api("/api/v1/store-requests", { timeoutMs: 10000 });
    const reqs = res.requests || [];
    if (!reqs.length) {
      listEl.innerHTML = `<p style="font-size:12.5px;color:var(--ink-2);margin:0;">Henüz mağaza isteği yok — ilk öneriyi sen yap!</p>`;
      return;
    }
    listEl.innerHTML = reqs.slice(0, 15).map(r => `
      <div style="display:flex;align-items:center;justify-content:space-between;gap:10px;padding:8px 12px;border:1px solid var(--border);border-radius:8px;background:var(--bg);">
        <div>
          <strong style="font-size:13px;color:var(--ink);">${escapeHtml(r.store_name || "")}</strong>
          ${r.store_url ? `<span style="font-size:11px;color:var(--ink-2);margin-left:6px;">${escapeHtml(r.store_url)}</span>` : ""}
        </div>
        <button type="button" class="secondary-button" style="font-size:12px;padding:5px 10px;width:auto;" onclick="voteForStoreRequest(${inlineJsArg(r.id)})">▲ Oy Ver (${Number(r.votes || 0)})</button>
      </div>
    `).join("");
  } catch {}
}

window.submitStoreRequest = async function(event) {
  event.preventDefault();
  const nameEl = document.getElementById("storeReqName");
  const urlEl = document.getElementById("storeReqUrl");
  const stEl = document.getElementById("storeReqStatus");
  const store_name = (nameEl?.value || "").trim();
  const store_url = (urlEl?.value || "").trim();
  if (store_name.length < 2) return;
  if (stEl) stEl.textContent = "Gönderiliyor…";
  try {
    await api("/api/v1/store-requests", {
      method: "POST",
      body: JSON.stringify({ store_name, store_url }),
      timeoutMs: 10000,
    });
    if (nameEl) nameEl.value = "";
    if (urlEl) urlEl.value = "";
    if (stEl) stEl.textContent = "Mağaza isteğin panoya eklendi!";
    loadStoreRequestBoard();
  } catch (err) {
    if (stEl) stEl.textContent = err.message || "İstek kaydedilemedi.";
  }
};

window.voteForStoreRequest = async function(reqId) {
  try {
    const res = await api(`/api/v1/store-requests/${encodeURIComponent(reqId)}/vote`, { method: "POST", timeoutMs: 10000 });
    showToast(res.already_voted ? "Bu mağaza için zaten oy verdin." : "Oyun kaydedildi!");
    loadStoreRequestBoard();
  } catch (err) {
    showToast(err.message || "Oy kaydedilemedi.");
  }
};

/* ── Bülten Açık Rıza Aboneliği (audit #86) ──────────────────────────────── */
window.submitNewsletterSubscription = async function(event) {
  event.preventDefault();
  const emailEl = document.getElementById("newsletterEmailInput");
  const consentEl = document.getElementById("newsletterConsentCheck");
  const statusEl = document.getElementById("newsletterSubscribeStatus");
  const email = (emailEl?.value || "").trim();
  if (!consentEl?.checked) {
    if (statusEl) statusEl.textContent = "Devam etmek için açık rıza kutucuğunu işaretlemelisin.";
    return;
  }
  if (statusEl) statusEl.textContent = "Kaydediliyor…";
  try {
    const res = await api("/api/v1/newsletter/subscribe", {
      method: "POST",
      body: JSON.stringify({ email, consent: true, stores: Object.keys(storeFollowState).filter(k => storeFollowState[k]) }),
      timeoutMs: 12000,
    });
    if (statusEl) {
      statusEl.innerHTML = `Abonelik onaylandı. İstediğin zaman <a href="${escapeHtml(res.unsubscribe_url || "/abonelikten-cik")}" style="color:var(--green-ink);font-weight:700;">tek tıkla çıkabilirsin</a>.`;
    }
    if (emailEl) emailEl.value = "";
    if (consentEl) consentEl.checked = false;
  } catch (err) {
    if (statusEl) statusEl.textContent = err.message || "Abonelik kaydedilemedi. Tekrar dene.";
  }
};

/* ── 81 İl / İlçe Aranabilir Seçici (audit #56, uydurma mesafe yok) ──────── */
let _trProvincesCache = null;

function _foldTrSearch(s) {
  return String(s || "")
    .replace(/İ/g, "i").replace(/I/g, "ı").toLowerCase()
    .replace(/ı/g, "i").replace(/ş/g, "s").replace(/ğ/g, "g")
    .replace(/ü/g, "u").replace(/ö/g, "o").replace(/ç/g, "c").trim();
}

async function initTrLocationPicker() {
  const provSel = document.getElementById("trProvinceSelect");
  const distSel = document.getElementById("trDistrictSelect");
  const searchEl = document.getElementById("trLocationSearch");
  const summaryEl = document.getElementById("trLocationSummary");
  if (!provSel || !distSel) return;

  const updateSummary = () => {
    const p = provSel.value;
    const d = distSel.value;
    if (summaryEl) summaryEl.textContent = p ? (d ? `${p} / ${d}` : p) : "Seçilmedi";
    try {
      localStorage.setItem("almadan_location_v1", JSON.stringify({ province: p, district: d }));
    } catch {}
  };

  const renderDistricts = (provinceName, preselect = "") => {
    const found = (_trProvincesCache || []).find(item => item.name === provinceName);
    if (!found) {
      distSel.innerHTML = `<option value="">İlçe seç</option>`;
      distSel.disabled = true;
      return;
    }
    distSel.disabled = false;
    distSel.innerHTML = `<option value="">Tüm ilçeler</option>` + found.districts
      .map(d => `<option value="${escapeHtml(d)}">${escapeHtml(d)}</option>`)
      .join("");
    if (preselect && found.districts.includes(preselect)) distSel.value = preselect;
  };

  const renderProvinces = (list, preselect = "") => {
    provSel.innerHTML = `<option value="">İl seç (81 il)</option>` + list
      .map(p => `<option value="${escapeHtml(p.name)}">${escapeHtml(p.code)} — ${escapeHtml(p.name)}</option>`)
      .join("");
    if (preselect) provSel.value = preselect;
  };

  try {
    if (!_trProvincesCache) {
      const r = await fetch("/static/tr-cities.json");
      if (r.ok) _trProvincesCache = await r.json();
    }
    if (!Array.isArray(_trProvincesCache)) return;
    let saved = { province: "", district: "" };
    try { saved = JSON.parse(localStorage.getItem("almadan_location_v1") || "{}") || {}; } catch {}
    renderProvinces(_trProvincesCache, saved.province || "");
    if (saved.province) renderDistricts(saved.province, saved.district || "");
    updateSummary();

    provSel.addEventListener("change", () => {
      renderDistricts(provSel.value);
      updateSummary();
    });
    distSel.addEventListener("change", updateSummary);
    searchEl?.addEventListener("input", () => {
      const q = _foldTrSearch(searchEl.value);
      if (!q) {
        renderProvinces(_trProvincesCache, provSel.value);
        return;
      }
      const matched = _trProvincesCache.filter(p =>
        _foldTrSearch(p.name).includes(q) ||
        p.code === q ||
        p.districts.some(d => _foldTrSearch(d).includes(q))
      );
      renderProvinces(matched);
      if (matched.length === 1) {
        provSel.value = matched[0].name;
        const distMatch = matched[0].districts.find(d => _foldTrSearch(d).includes(q)) || "";
        renderDistricts(matched[0].name, distMatch);
        updateSummary();
      }
    });
  } catch (e) {
    // Sessizce geç — il listesi yüklenemezse sepet normal çalışır
  }
}

function renderStoreCard(s) {
  const followed = storeFollowState[s.slug];
  const count    = storeFollowerCounts[s.slug] || 0;
  const initial  = escapeHtml(s.name.charAt(0).toUpperCase());
  const bgColor  = getStoreColor(s.slug);
  const desc     = s.description ? `<div class="store-desc">${escapeHtml(s.description)}</div>` : "";
  return `
    <div class="store-card ${followed ? "followed" : ""}" id="scard-${s.slug}">
      <div class="store-card-header">
        <div class="store-avatar" style="background-color: ${bgColor}; color: white; width: 36px; height: 36px; border-radius: 8px; display: flex; align-items: center; justify-content: center; font-size: 18px; font-weight: 800; flex-shrink: 0; box-shadow: 0 2px 4px rgba(0,0,0,0.1);">${initial}</div>
        <div>
          <div class="store-name">${escapeHtml(s.name)}</div>
          <div class="store-cat">${escapeHtml(s.category)}</div>
        </div>
      </div>
      ${s.publication_note ? `<div class="store-note">📅 ${escapeHtml(s.publication_note)}</div>` : ""}
      ${desc}
      <button class="btn-follow ${followed ? "active" : ""}" onclick="toggleFollow(${inlineJsArg(s.slug)}, ${inlineJsArg(s.name)})" id="sfbtn-${escapeHtml(s.slug)}">
        ${followed ? "✓ Takip Ediliyor" : "+ Takibe Al"}
      </button>
      ${s.notify_info ? `<div class="store-notify-info" style="margin-top:8px;font-size:11px;line-height:1.4;color:var(--ink-2,#687068);background:rgba(40,122,80,0.06);border-radius:8px;padding:6px 8px;">${escapeHtml(s.notify_info)}</div>` : ""}
    </div>`;
}

async function toggleFollow(slug, name) {
  const btn      = document.getElementById(`sfbtn-${slug}`);
  const card     = document.getElementById(`scard-${slug}`);
  const countEl  = document.getElementById(`scount-${slug}`);
  const isFollowed = storeFollowState[slug];

  // Optimistic UI
  storeFollowState[slug] = !isFollowed;
  storeFollowerCounts[slug] = Math.max(0, (storeFollowerCounts[slug] || 0) + (isFollowed ? -1 : 1));
  btn.textContent = isFollowed ? "+ Takibe Al" : "✓ Takip Ediliyor";
  btn.classList.toggle("active", !isFollowed);
  card.classList.toggle("followed", !isFollowed);
  if (countEl) {
    const c = storeFollowerCounts[slug];
    countEl.textContent = c > 0 ? `👥 ${c} kişi takipte` : "İlk takipçi ol!";
  }

  try {
    await api(`/api/stores/${encodeURIComponent(slug)}/follow`, {
      method: isFollowed ? "DELETE" : "POST",
    });
    showToast(isFollowed
      ? `<strong>${escapeHtml(name)}</strong> takipten çıkarıldı.`
      : `<div style="display:flex; flex-direction:column; gap:4px; text-align:left;">
           <strong>✓ ${escapeHtml(name)} takibe alındı</strong>
           <span style="font-size:11.5px; opacity:0.95;">Bu mağazada kampanya veya önemli fiyat düşüşleri olduğunda anında bildirim alacaksın.</span>
         </div>`);
    // Takip değişince bültenleri yeniden yükle (liste güncellensin)
    if (!isFollowed) loadStores();
  } catch (error) {
    storeFollowState[slug] = isFollowed;
    storeFollowerCounts[slug] = Math.max(0, (storeFollowerCounts[slug] || 0) + (isFollowed ? 1 : -1));
    btn.textContent = isFollowed ? "✓ Takip Ediliyor" : "+ Takibe Al";
    btn.classList.toggle("active", isFollowed);
    card.classList.toggle("followed", isFollowed);
    if (countEl) {
      const c = storeFollowerCounts[slug];
      countEl.textContent = c > 0 ? `👥 ${c} kişi takipte` : "İlk takipçi ol!";
    }
    if (isLoginRequiredError(error)) {
      promptLoginForTracking("Bir mağazayı takibe almak için hesap açman gerekiyor.");
    } else {
      showToast(escapeHtml(error?.message || "Bağlantı hatası, tekrar dene."));
    }
  }
}

/* ── Rehber Popup Sistemi ────────────────────────────────────────────────── */

const GUIDES = {
  discover: {
    icon: "🔍",
    title: "Fiyat karşılaştırması nasıl yapılır?",
    steps: [
      "Herhangi bir marketten ürünün linkini kopyala",
      "Yukarıdaki kutuya yapıştır ve Fiyat Bul'a bas",
      "Ya da barkod butonuyla ürünü tara — anında karşılaştır",
    ],
  },
  tracking: {
    icon: "📡",
    title: "Fiyat takibi nasıl çalışır?",
    steps: [
      "Fiyat Bul sonuçlarında 'Takibe Al' butonuna bas",
      "Fiyat düşünce otomatik bildirim alırsın",
      "Hatırlatıcı kurarak stok bitmeden seni uyaralım",
    ],
  },
  bulletins: {
    icon: "🏪",
    title: "Mağaza bültenleri nasıl çalışır?",
    steps: [
      "Takip etmek istediğin mağazanın kartına tıkla",
      "Mağaza kampanya başlatınca sana bildirim gönderilir",
      "Birden fazla mağazayı aynı anda takip edebilirsin",
    ],
  },
  savings: {
    icon: "💰",
    title: "Tasarruf sayfası ne gösterir?",
    steps: [
      "Takip ettiğin ürünlerde yakaladığın fiyat farklarını görürsün",
      "Harcamalarını kategorilere göre analiz eder",
      "Fişlerini ekleyerek aylık bütçeni takip et",
    ],
  },
  cart: {
    icon: "🛒",
    title: "Sepet ve listeler nasıl kullanılır?",
    steps: [
      "Almak istediğin ürünleri sepetine ekle",
      "Listeyi bir bağlantı ile arkadaşlarınla paylaş",
      "Toplu alışverişte en uygun mağazayı hesaplar",
    ],
  },
};

const GUIDE_KEY = "almadan_guide_dismissed_v1";

function _getDismissed() {
  try { return JSON.parse(localStorage.getItem(GUIDE_KEY) || "{}"); } catch { return {}; }
}
function _setDismissed(view) {
  const d = _getDismissed(); d[view] = true;
  localStorage.setItem(GUIDE_KEY, JSON.stringify(d));
}

function showGuide(view) {
  const guide = GUIDES[view];
  if (!guide || _getDismissed()[view]) return;

  // Önce eski varsa kaldır
  document.getElementById(`guide-${view}`)?.remove();

  const el = document.createElement("div");
  el.className = "guide-popup";
  el.id = `guide-${view}`;
  el.innerHTML = `
    <div class="guide-icon">${guide.icon}</div>
    <div class="guide-body">
      <div class="guide-title">${guide.title}</div>
      <ul class="guide-steps">
        ${guide.steps.map((s, i) => `<li data-step="${i + 1}">${s}</li>`).join("")}
      </ul>
    </div>
    <button class="guide-close" onclick="dismissGuide('${view}')" aria-label="Kapat">✕</button>
  `;

  // Her view'in ilk container'ına ekle
  const viewId = `${view}View`;
  const viewEl = document.getElementById(viewId);
  if (!viewEl) return;
  const target = viewEl.querySelector(".section-heading, .page-guide, .intro-band");
  if (target) {
    target.insertAdjacentElement("afterend", el);
  } else {
    viewEl.prepend(el);
  }
}

function dismissGuide(view) {
  _setDismissed(view);
  const el = document.getElementById(`guide-${view}`);
  if (!el) return;
  el.classList.add("hiding");
  setTimeout(() => el.remove(), 230);
}

function resetGuides() {
  localStorage.removeItem(GUIDE_KEY);
  showToast("Rehberler sıfırlandı — sekmeleri ziyaret et.");
}

/* ── Link Kılavuzu Popup ─────────────────────────────────────────────────── */

const LINK_GUIDE_APPS = [
  {
    icon: "🛒",
    name: "Migros, CarrefourSA, A101, BİM",
    steps: `Ürün sayfasını aç → tarayıcının <b>adres çubuğuna</b> dokun → linki kopyala → Almadan'a yapıştır.
            <div style="margin-top: 6px;">
              <a href="#" onclick="event.preventDefault(); const d = document.getElementById('marketAppsDetails'); if(d.style.display==='none'){d.style.display='block'; this.innerText='Mobil uygulamalar için anlatımı gizle ▴';}else{d.style.display='none'; this.innerText='Mobil uygulamalar için tek tek anlatım ▾';}" style="color: var(--green-ink); font-weight: 600; text-decoration: none; display: inline-flex; align-items: center; gap: 4px; padding: 4px 0;">Mobil uygulamalar için tek tek anlatım ▾</a>
            </div>
            <div id="marketAppsDetails" style="display: none; margin-top: 8px; padding: 12px; background: rgba(0,0,0,0.03); border: 1px solid rgba(0,0,0,0.05); border-radius: 8px; font-size: 13px; line-height: 1.6; color: var(--ink);">
              <div style="margin-bottom: 6px;"><b>Migros:</b> Ürün sayfasının sağ üst köşesindeki <i>Paylaş</i> butonuna bas → <i>Bağlantıyı Kopyala</i>'yı seç.</div>
              <div style="margin-bottom: 6px;"><b>CarrefourSA:</b> Ürün detayında sağ üstteki <i>Paylaş</i> ikonuna tıkla → <i>Kopyala</i>'yı seç.</div>
              <div style="margin-bottom: 6px;"><b>A101:</b> Ürün görselinin sağ üst kısmındaki <i>Paylaş</i> simgesine dokun → <i>Bağlantıyı Kopyala</i>.</div>
              <div><b>BİM:</b> Ürün detay sayfasında <i>Paylaş</i> butonuna bas → <i>Panoya Kopyala</i> işlemini yap.</div>
            </div>`,
  },
  {
    icon: "📦",
    name: "Trendyol",
    steps: "Ürün sayfası → sağ üstteki <b>paylaş</b> simgesi → <b>Bağlantıyı Kopyala</b> → Almadan'a yapıştır.",
  },
  {
    icon: "🌐",
    name: "Hepsiburada",
    steps: "Ürün sayfası → üstteki <b>⋯ Daha Fazla</b> → <b>Linki Kopyala</b> → Almadan'a yapıştır.",
  },
  {
    icon: "🛍️",
    name: "n11, GittiGidiyor, diğer siteler",
    steps: "Ürün sayfasını aç → tarayıcı adres çubuğundaki <b>URL'yi</b> kopyala → Almadan'a yapıştır.",
  },
  {
    icon: "📱",
    name: "Mobil uygulama kullanıyorsan",
    steps: "Ürün sayfası → uygulamanın <b>Paylaş</b> butonu → <b>Bağlantıyı Kopyala</b> seç → Almadan'a gel, kutuya basılı tut → Yapıştır.",
  },
];

function showLinkGuide(autoTriggered = false) {
  if (document.getElementById("linkGuideOverlay")) return;

  const overlay = document.createElement("div");
  overlay.className = "link-guide-overlay";
  overlay.id = "linkGuideOverlay";
  overlay.onclick = e => { if (e.target === overlay) closeLinkGuide(); };

  overlay.innerHTML = `
    <div class="link-guide-modal" role="dialog" aria-modal="true" aria-labelledby="lgTitle">
      <button class="link-guide-close" onclick="closeLinkGuide()" aria-label="Kapat">✕</button>
      <h3 id="lgTitle">${autoTriggered ? "⚠️ Geçersiz link girildi" : "🔗 Ürün linki nasıl bulunur?"}</h3>
      <p class="subtitle">${autoTriggered
        ? "Girdiğin adres bir ürün linki gibi görünmüyor. Aşağıdan doğru linki nasıl kopyalayacağını öğren:"
        : "Alışveriş uygulamasından ürün linkini şu şekilde kopyalayabilirsin:"
      }</p>
      ${LINK_GUIDE_APPS.map(a => `
        <div class="link-guide-app">
          <div class="link-guide-app-icon">${a.icon}</div>
          <div>
            <div class="link-guide-app-name">${a.name}</div>
            <div class="link-guide-app-steps">${a.steps}</div>
          </div>
        </div>
      `).join("")}
      <div class="link-guide-tip">💡 İpucu: Barkod butonu ile kameranı açıp ürün barkodunu taratabilirsin — link gerekmez!</div>
    </div>
  `;

  document.body.appendChild(overlay);
  document.addEventListener("keydown", _lgEscHandler);
}

function closeLinkGuide() {
  const overlay = document.getElementById("linkGuideOverlay");
  if (!overlay) return;
  overlay.style.animation = "fadeOut .15s ease forwards";
  overlay.style.setProperty("--tw-opacity", "0");
  overlay.style.opacity = "0";
  setTimeout(() => overlay.remove(), 160);
  document.removeEventListener("keydown", _lgEscHandler);
}

function _lgEscHandler(e) { if (e.key === "Escape") closeLinkGuide(); }

function _isValidProductUrl(val) {
  if (!val) return false;
  try {
    const url = new URL(val);
    return url.protocol === "https:" || url.protocol === "http:";
  } catch {
    return false;
  }
}

/* ── Ortak Yeniden Kullanılabilir Barkod Tarayıcı Bileşeni (audit #51) ───── */

let _mainScanner = null;
let _mainScannerRunning = false;
let _mainScanLocked = false;
let _barcodeScannerMode = "search"; // "search" | "cart"

function openBarcodeScanner(options = {}) {
  _barcodeScannerMode = options.mode === "cart" ? "cart" : "search";
  const area = document.getElementById("mainBarcodeScanArea");
  if (!area) return;
  area.classList.remove("hidden");
  area.classList.toggle("barcode-modal-active", _barcodeScannerMode === "cart");
  const btn = document.getElementById("mainBarcodeBtn");
  if (btn && _barcodeScannerMode === "search") btn.style.display = "none";
  _startMainScanner();
}

function openMainBarcodeScanner() {
  openBarcodeScanner({ mode: "search" });
}

function closeMainBarcodeScanner() {
  _stopMainScanner();
  const area = document.getElementById("mainBarcodeScanArea");
  if (area) {
    area.classList.add("hidden");
    area.classList.remove("barcode-modal-active");
  }
  const btn = document.getElementById("mainBarcodeBtn");
  if (btn) btn.style.display = "";
}

async function _handleDecodedBarcode(code) {
  if (_barcodeScannerMode === "cart") {
    await lookupAndAddBarcode(code);
  } else {
    await searchByBarcode(code);
  }
}

async function _startMainScanner() {
  if (_mainScannerRunning) return;
  const statusEl = document.getElementById("mainBarcodeStatusText");
  try {
    await ensureHtml5Qrcode();
  } catch {
    if (statusEl) {
      statusEl.textContent = "Kamera kütüphanesi yüklenemedi. Aşağıdan barkod numarası girebilir veya fotoğraf seçebilirsin.";
    }
    return;
  }
  try {
    _mainScanner = new Html5Qrcode("mainHtml5QrReader", { verbose: false });
    await _mainScanner.start(
      { facingMode: "environment" },
      {
        fps: 10,
        qrbox: (w, h) => ({ width: Math.floor(Math.min(w * 0.8, 280)), height: Math.floor(Math.min(h * 0.35, 120)) }),
        aspectRatio: 1.777778,
        formatsToSupport: [
          Html5QrcodeSupportedFormats.EAN_13,
          Html5QrcodeSupportedFormats.EAN_8,
          Html5QrcodeSupportedFormats.UPC_A,
          Html5QrcodeSupportedFormats.UPC_E,
        ],
      },
      async (decoded) => {
        const code = String(decoded || "").replace(/\D/g, "");
        if (_mainScanLocked || ![8, 12, 13].includes(code.length)) return;
        _mainScanLocked = true;
        await _stopMainScanner();
        closeMainBarcodeScanner();
        await _handleDecodedBarcode(code);
        _mainScanLocked = false;
      },
      () => {},
    );
    _mainScannerRunning = true;
    if (statusEl) {
      statusEl.textContent = "Barkodu kamera çerçevesine hizala veya aşağıdan numarayı gir.";
    }
  } catch (e) {
    if (statusEl) {
      statusEl.textContent = "Kamera erişimi yok — aşağıdan 8/12/13 haneli barkod numarası girebilir veya fotoğraf yükleyebilirsin.";
    }
  }
}

window.submitMainManualBarcode = async function() {
  const input = document.getElementById("mainManualBarcodeInput");
  const raw = String(input?.value || "").replace(/\D/g, "");
  if (![8, 12, 13, 14].includes(raw.length)) {
    showToast("8, 12 veya 13 haneli geçerli bir barkod numarası gir.");
    input?.focus();
    return;
  }
  closeMainBarcodeScanner();
  await _handleDecodedBarcode(raw);
};

async function _stopMainScanner() {
  if (!_mainScanner || !_mainScannerRunning) return;
  try { await _mainScanner.stop(); _mainScanner.clear(); } catch {}
  _mainScannerRunning = false;
}

async function searchByBarcode(code) {
  showToast("Barkod aranıyor: " + code);
  const overlay = document.getElementById("quantumScanOverlay");
  const progressText = document.getElementById("quantumScanProgress");
  if (overlay) overlay.style.display = "flex";
  if (progressText) progressText.innerText = "Barkod ürünü tanımlanıyor…";

  try {
    const res = await api(`/api/barcode/${code}`);
    if (overlay) overlay.style.display = "none";
    _renderBarcodeResponse(res, code);
  } catch (e) {
    if (overlay) overlay.style.display = "none";
    showToast("Barkod sorgulanamadı: " + (e.message || e));
  }
}

function _renderBarcodeResponse(res, code) {
  if (res && res.found && res.results && res.results.length > 0) {
    switchView("discover");
    saveToSearchHistory(res.title || code);
    showSearchResults({
      products: res.results,
      query: res.search_query || res.title || code,
      category: res.suggested_category || "general",
      market_analysis: res.market_analysis,
    });
    showToast("✓ Barkod tanındı: " + escapeHtml(res.title || code));
  } else if (res && res.found) {
    switchView("discover");
    showToast(escapeHtml(res.title || code) + " — mağazalarda fiyat bulunamadı.");
    showBarcodeTeachDialog(code, res.title || "");
  } else if (res && res.invalid_checksum) {
    // Kontrol hanesi tutmayan (yanlış yazılmış) barkod: "tanıt" penceresi
    // açılırsa kullanıcı hatalı kodu kalıcı olarak kaydeder.
    showToast(res.message || "Barkod numarası hatalı görünüyor.");
  } else {
    showBarcodeTeachDialog(code, "");
  }
}

// Katalogda olmayan barkod: kullanıcı ürün adını 1 kez girer → anında karşılaştırılır
// ve barkod veritabanına kaydedilir (sonraki herkes için otomatik tanınır).
function showBarcodeTeachDialog(barcode, prefillTitle) {
  const dialog = document.getElementById("productDialog");
  const content = document.getElementById("dialogContent");
  if (!dialog || !content) { showToast("Barkod bulunamadı: " + barcode); return; }
  content.innerHTML = `
    <div class="dialog-body" style="max-width: 440px;">
      <h3 style="margin:0 0 4px; font-size:17px;">Bu barkodu henüz tanımıyoruz</h3>
      <p style="margin:0 0 14px; font-size:12px; color:var(--ink-light);">Barkod: <code>${escapeHtml(barcode)}</code></p>
      <div class="page-guide" style="margin-bottom:14px;">
        <i data-lucide="info"></i>
        <span style="font-size:12px;">Etikette yazan ürün adını yaz veya ürün etiketinin fotoğrafını çekip OCR ile okut — fiyatları hemen karşılaştıralım.</span>
      </div>
      <div style="margin-bottom:12px;" data-feature-flag="ocr_barcode_fallback">
        <label for="barcodeLabelOcrInput" class="secondary-button" style="display:inline-flex;align-items:center;justify-content:center;gap:6px;width:100%;cursor:pointer;font-size:12.5px;padding:8px 12px;">
          <i data-lucide="camera" style="width:14px;height:14px;"></i> Etiket Fotoğrafından Ürün Adı Oku (OCR)
        </label>
        <input id="barcodeLabelOcrInput" type="file" accept="image/*" capture="environment" style="display:none" onchange="runBarcodeLabelOcrFallback(event)">
        <p id="barcodeLabelOcrStatus" style="font-size:11.5px;color:var(--ink-2);margin:6px 0 0;"></p>
      </div>
      <label style="font-size:12px; font-weight:700; color:var(--ink-light); display:block; margin-bottom:4px;">ÜRÜN ADI *</label>
      <input id="teachBarcodeTitle" class="form-input" value="${escapeHtml(prefillTitle || "")}" placeholder="örn: Ülker Çikolatalı Gofret 36 g" style="width:100%; margin-bottom:10px;">
      <label style="font-size:12px; font-weight:700; color:var(--ink-light); display:block; margin-bottom:4px;">MARKA (opsiyonel)</label>
      <input id="teachBarcodeBrand" class="form-input" placeholder="örn: Ülker" style="width:100%;">
      <div style="display:flex; gap:10px; margin-top:16px;">
        <button class="secondary-button" style="flex:1;" onclick="closeDialog()">Vazgeç</button>
        <button class="primary-button" style="flex:2;" onclick="submitBarcodeTeach(${inlineJsArg(barcode)})">Fiyatları Karşılaştır</button>
      </div>
    </div>`;
  if (!dialog.open) dialog.showModal();
  lucide.createIcons();
  setTimeout(() => document.getElementById("teachBarcodeTitle")?.focus(), 100);
}

window.runBarcodeLabelOcrFallback = async function(event) {
  const file = event.target?.files?.[0];
  if (!file) return;
  const st = document.getElementById("barcodeLabelOcrStatus");
  if (st) st.textContent = "Etiket fotoğrafı okunuyor…";
  try {
    const base64 = await compressReceiptImage(file);
    const res = await api("/api/v1/barcode/ocr-label", {
      method: "POST",
      body: JSON.stringify({ image_base64: base64 }),
      timeoutMs: 20000,
    });
    const q = (res.extracted_query || "").trim();
    if (!q) {
      if (st) st.textContent = "Etikette ürün adı okunamadı; aşağıya elle yazabilirsin.";
      return;
    }
    const titleEl = document.getElementById("teachBarcodeTitle");
    if (titleEl) titleEl.value = q;
    if (st) st.textContent = `Okunan ürün: "${q}" — kontrol edip Fiyatları Karşılaştır'a bas.`;
  } catch (err) {
    if (st) st.textContent = err.message || "Etiket okunamadı; ürün adını aşağıya yazabilirsin.";
  } finally {
    if (event.target) event.target.value = "";
  }
};

async function submitBarcodeTeach(barcode) {
  const title = document.getElementById("teachBarcodeTitle")?.value.trim();
  const brand = document.getElementById("teachBarcodeBrand")?.value.trim() || "";
  if (!title || title.length < 2) {
    document.getElementById("teachBarcodeTitle")?.focus();
    return;
  }
  closeDialog();
  const overlay = document.getElementById("quantumScanOverlay");
  const progressText = document.getElementById("quantumScanProgress");
  if (overlay) overlay.style.display = "flex";
  if (progressText) progressText.innerText = "Mağaza fiyatları karşılaştırılıyor…";
  try {
    const res = await api("/api/barcode/register", {
      method: "POST",
      body: JSON.stringify({ barcode, title, brand }),
    });
    if (overlay) overlay.style.display = "none";
    if (res.results && res.results.length) {
      _renderBarcodeResponse(res, barcode);
    } else {
      await runTextProductSearch(title);
    }
  } catch (e) {
    if (overlay) overlay.style.display = "none";
    await runTextProductSearch(title);
  }
}

// Ana sayfa: fotoğraftan / galeriden barkod okuma (kamera odaklamayanlar için)
async function scanMainBarcodeImage(event) {
  const file = event.target.files?.[0];
  if (!file) return;
  try {
    let code = "";
    if ("BarcodeDetector" in window) {
      try {
        const detector = new BarcodeDetector({ formats: ["ean_13", "ean_8", "upc_a", "upc_e"] });
        const bitmap = await createImageBitmap(file);
        const found = await detector.detect(bitmap);
        bitmap.close && bitmap.close();
        if (found.length) code = String(found[0].rawValue || "");
      } catch {}
    }
    if (!code) {
      await ensureHtml5Qrcode();
      const tmpId = "mainBarcodeFileReader";
      let tmp = document.getElementById(tmpId);
      if (!tmp) {
        tmp = document.createElement("div");
        tmp.id = tmpId;
        tmp.style.display = "none";
        document.body.appendChild(tmp);
      }
      const reader = new Html5Qrcode(tmpId, { verbose: false });
      try {
        code = String(await reader.scanFile(file, false) || "");
      } finally {
        try { reader.clear(); } catch {}
      }
    }
    code = code.replace(/\D/g, "");
    if (![8, 12, 13].includes(code.length)) {
      showToast("Fotoğrafta okunabilir barkod bulunamadı. Barkod numarasını arama kutusuna yazabilirsin.");
      return;
    }
    closeMainBarcodeScanner();
    await _handleDecodedBarcode(code);
  } catch (error) {
    showToast("Fotoğrafta barkod okunamadı. Numarayı arama kutusuna yazmayı dene.");
  } finally {
    event.target.value = "";
  }
}

/* ── Yeni: Satıcı Seçim Akışı ─────────────────────────────────────────────── */

function formatFreshnessLabel(a) {
  // Cache/scrape zaman damgasi varsa gercek "X dakika once" metni uret;
  // yoksa uydurma kesin zaman GOSTERME, genel bir ifadeyle yetin.
  const ts = a && a.extra_info && (a.extra_info.checked_at || a.extra_info.seen_at || a.extra_info.scraped_at);
  if (!ts) return "az önce kontrol edildi";
  const t = new Date(ts).getTime();
  if (!t || isNaN(t)) return "az önce kontrol edildi";
  const diffMin = Math.max(0, Math.round((Date.now() - t) / 60000));
  if (diffMin < 1) return "az önce kontrol edildi";
  if (diffMin < 60) return `${diffMin} dakika önce kontrol edildi`;
  const diffHour = Math.round(diffMin / 60);
  if (diffHour < 24) return `${diffHour} saat önce kontrol edildi`;
  const diffDay = Math.round(diffHour / 24);
  return `${diffDay} gün önce kontrol edildi`;
}

async function showSellerSelectionDialog(parsed) {
  const dialog = document.getElementById("sellerSelectionDialog");
  const content = document.getElementById("sellerSelectionContent");
  if (!dialog || !content) return;

  dialog.showModal();
  content.innerHTML = `
    <div style="text-align:center; padding: 30px 20px;">
      <span class="spinner" style="display:inline-block; width:28px; height:28px; border-color:#287a50; border-right-color:transparent; border-width:3px;"></span>
      <p id="sellerSelectionStatusText" style="margin-top:16px; font-weight:700; font-size:15px; color:var(--ink); transition: opacity .25s ease;">En iyi fiyatlar toplanıyor...</p>
    </div>
  `;

  const sellerStatusPhases = [
    "Mağazalar taranıyor…",
    "Fiyatlar karşılaştırılıyor…",
    "Doğru ürün eşleştiriliyor…",
    "Son rötuşlar yapılıyor…",
  ];
  let sellerPhaseIndex = 0;
  const sellerStatusEl = document.getElementById("sellerSelectionStatusText");
  const sellerStatusTimer = sellerStatusEl ? setInterval(() => {
    sellerPhaseIndex = (sellerPhaseIndex + 1) % sellerStatusPhases.length;
    sellerStatusEl.style.opacity = "0";
    setTimeout(() => {
      if (!sellerStatusEl.isConnected) return;
      sellerStatusEl.textContent = sellerStatusPhases[sellerPhaseIndex];
      sellerStatusEl.style.opacity = "1";
    }, 250);
  }, 1400) : null;

  try {
    const data = await api("/api/find-alternatives", {
      method: "POST",
      body: JSON.stringify({ title: parsed.title, original_url: parsed.canonical_url, source: parsed.source, image_url: parsed.image_url, price: parsed.price || null })
    });
    let alts = data.alternatives || [];
    // alts aynı diziye referans — mutasyonlardan ÖNCE backend sonuç sayısını sakla
    const backendAltCount = alts.length;

    // İlk taramada yakalanan satıcılar varsa birleştir
    if (parsed.extra_info && parsed.extra_info.otherMerchants) {
      const existingUrls = new Set(alts.map(a => a.url));
      parsed.extra_info.otherMerchants.forEach(m => {
        if (!existingUrls.has(m.url)) {
          alts.push(m);
        }
      });
    }

    // Asıl ürünü listede yoksa başa ekle
    const origPrice = parsed.price || 0;
    const origFound = alts.find(a => Math.abs((a.price || 0) - origPrice) < 1 && String(a.source || "").toLowerCase().includes(String(parsed.source || "").toLowerCase()));
    if (!origFound && parsed.price) {
      alts.unshift({
        title: parsed.title,
        price: parsed.price,
        source: parsed.source,
        url: parsed.canonical_url,
        image_url: parsed.image_url,
        extra_info: parsed.extra_info || {}
      });
    }

    if (alts.length === 0) {
      const links = data.search_links || [];
      const linksHtml = links.length ? `
        <p style="font-size:13px; color:var(--ink-2); margin:16px 0 10px; text-align:left;">Bu mağazalarda kendin aramaya devam edebilirsin:</p>
        <div style="display:flex; flex-direction:column; gap:8px;">
          ${links.map(l => `<a href="${escapeHtml(l.url)}" target="_blank" rel="nofollow noopener noreferrer" style="display:flex; justify-content:space-between; align-items:center; padding:11px 14px; border:1.5px solid var(--border); border-radius:10px; text-decoration:none; color:var(--ink); font-weight:600; font-size:14px;"><span>🔎 ${escapeHtml(l.label)}</span><span style="color:var(--green-ink);">→</span></a>`).join("")}
        </div>` : "";
      content.innerHTML = `
        <div style="text-align:center; padding: 24px 20px;">
          <h3 style="margin:0 0 8px 0; font-size:18px; font-weight:800; color:var(--ink);">Otomatik Eşleşme Bulunamadı</h3>
          <p style="font-size:13px; color:var(--ink-2);">Bu ürünü diğer mağazalarda otomatik bulamadık.</p>
          ${linksHtml}
          <button class="primary-button" style="width:100%; border-radius:10px; padding:12px; font-weight:700; margin-top:16px;" data-parsed='${escapeHtml(JSON.stringify(parsed))}' onclick="document.getElementById('sellerSelectionDialog').close(); showParsedProduct(JSON.parse(this.getAttribute('data-parsed')));">
            Mevcut Ürünü Takip Et
          </button>
        </div>
      `;
      return;
    }

    const storeCount = new Set(alts.map(a => a.source)).size;
    const headerLabel = storeCount === alts.length
      ? `${alts.length} Mağazada Karşılaştırma`
      : `${alts.length} Sonuç, ${storeCount} Mağazada Karşılaştırma`;

    // Filtre için ham veriyi sakla — re-render bundan yapılır.
    state.sellerAlts = alts;
    state.sellerFilters = { inStockOnly: false, fastDeliveryOnly: false };

    let listHtml = `
      <div style="margin-bottom:16px; padding-right:34px;">
        <h3 style="margin:0 0 4px 0; font-size:20px; font-weight:800; color:var(--ink);">🛒 ${headerLabel}</h3>
        <p id="sellerSavingsHint" style="margin:0; font-size:13px; color:var(--ink-2);"></p>
      </div>
      <div style="display:flex; flex-wrap:wrap; align-items:center; gap:14px; margin-bottom:12px; padding:8px 10px; border:1px solid var(--line); border-radius:8px; background:var(--surface);">
        <label style="display:flex; align-items:center; gap:5px; font-size:12px; color:var(--ink-2); font-weight:600; cursor:pointer;">
          <input type="checkbox" id="sellerFilterInStock" onchange="updateSellerFilters()"> Sadece stokta olanlar
        </label>
        <label style="display:flex; align-items:center; gap:5px; font-size:12px; color:var(--ink-2); font-weight:600; cursor:pointer;">
          <input type="checkbox" id="sellerFilterFastDelivery" onchange="updateSellerFilters()"> Hızlı kargo
        </label>
      </div>
      <div id="sellerResultsContainer"></div>
    `;

    // Backend hiç alternatif bulamadıysa (sadece orijinal ürün varsa) arama linklerini de göster
    const fallbackLinks = data.search_links || [];
    if (backendAltCount === 0 && fallbackLinks.length) {
      listHtml += `
        <p style="font-size:13px; color:var(--ink-2); margin:16px 0 10px;">Bu mağazalarda kendin aramaya devam edebilirsin:</p>
        <div style="display:flex; flex-direction:column; gap:8px;">
          ${fallbackLinks.map(l => `<a href="${escapeHtml(l.url)}" target="_blank" rel="nofollow noopener noreferrer" style="display:flex; justify-content:space-between; align-items:center; padding:11px 14px; border:1.5px solid var(--border); border-radius:10px; text-decoration:none; color:var(--ink); font-weight:600; font-size:14px;"><span>🔎 ${escapeHtml(l.label)}</span><span style="color:var(--green-ink);">→</span></a>`).join("")}
        </div>`;
    }
    content.innerHTML = listHtml;
    renderSellerResults();

  } catch(e) {
    console.error("Satıcı Seçim Ekranı Hatası:", e);
    dialog.close();
    showParsedProduct(parsed); // Hata durumunda asıl ekrana düş
  } finally {
    if (sellerStatusTimer) clearInterval(sellerStatusTimer);
  }
}

function updateSellerFilters() {
  const inStock = document.getElementById("sellerFilterInStock");
  const fastDelivery = document.getElementById("sellerFilterFastDelivery");
  state.sellerFilters = {
    inStockOnly: !!(inStock && inStock.checked),
    fastDeliveryOnly: !!(fastDelivery && fastDelivery.checked),
  };
  renderSellerResults();
}

function renderSellerResults() {
  const container = document.getElementById("sellerResultsContainer");
  const hint = document.getElementById("sellerSavingsHint");
  if (!container) return;

  const allAlts = state.sellerAlts || [];
  const filters = state.sellerFilters || {};
  let alts = allAlts.filter(a => {
    const info = a.extra_info || {};
    if (filters.inStockOnly && info.out_of_stock) return false;
    if (filters.fastDeliveryOnly && !info.fast_delivery) return false;
    return true;
  });

  if (!alts.length) {
    container.innerHTML = `<p style="text-align:center; padding:24px; color:var(--ink-2); font-size:13px;">Seçili filtrelere uyan satıcı bulunamadı.</p>`;
    if (hint) hint.textContent = "";
    return;
  }

  const validPrices = alts.filter(a => a.price > 0).map(a => a.price);
  const minPrice = validPrices.length ? Math.min(...validPrices) : 0;
  const maxPrice = validPrices.length ? Math.max(...validPrices) : 0;
  const savings = maxPrice - minPrice;
  if (hint) {
    hint.innerHTML = savings > 1
      ? `💰 En pahalı satıcıya göre <b style="color:var(--green-ink);">${currency.format(savings)}</b> tasarruf edebilirsin!`
      : "Bir mağaza seçip takibe alarak fiyat düşüşlerini takip et.";
  }

  container.innerHTML = renderSellerTable(alts, maxPrice);
}

function renderSellerTable(alts, maxPrice) {
  let rows = "";
  alts.forEach((a, idx) => {
    const brand = getStoreBrand(a.source);
    const isCheapest = idx === 0 && a.price > 0;
    const escapedJson = escapeHtml(JSON.stringify(a));
    const info = a.extra_info || {};
    const stockLabel = info.out_of_stock ? "Stokta yok" : "Stokta var";
    const deliveryLabel = info.fast_delivery ? "Hızlı kargo" : "Standart kargo";
    rows += `
      <tr onclick="selectSellerAndProceed(this)" data-seller='${escapedJson}' style="cursor:pointer; border-bottom:1px solid var(--line); ${isCheapest ? 'background:rgba(40,122,80,.06);' : ''}">
        <td style="padding:8px 10px; font-weight:700; color:${brand.color};"><span style="display:inline-flex; align-items:center; gap:6px; flex-wrap:wrap;">${escapeHtml(brand.name)}${isCheapest ? ' <span style="white-space:nowrap; font-size:9px; background:#287a50; color:#fff; padding:2px 6px; border-radius:4px; font-weight:800;">EN UCUZ</span>' : ''}</span></td>
        <td style="padding:8px 10px; font-weight:800; color:var(--ink);">${currency.format(a.price)}</td>
        <td style="padding:8px 10px; font-size:12px; color:${info.out_of_stock ? '#c62828' : 'var(--ink-2)'};">${stockLabel}</td>
        <td style="padding:8px 10px; font-size:12px; color:${info.fast_delivery ? '#ef6c00' : 'var(--ink-2)'};">${deliveryLabel}</td>
        <td style="padding:8px 10px; font-size:11px; color:var(--ink-2);">${escapeHtml(formatFreshnessLabel(a))}</td>
      </tr>`;
  });

  return `
    <div style="max-height:60vh; overflow:auto;" class="custom-scrollbar">
      <table style="width:100%; border-collapse:collapse; font-size:13px;">
        <thead>
          <tr style="border-bottom:2px solid var(--line); text-align:left;">
            <th style="padding:8px 10px; font-size:11px; color:var(--ink-2); text-transform:uppercase;">Mağaza</th>
            <th style="padding:8px 10px; font-size:11px; color:var(--ink-2); text-transform:uppercase;">Fiyat</th>
            <th style="padding:8px 10px; font-size:11px; color:var(--ink-2); text-transform:uppercase;">Stok</th>
            <th style="padding:8px 10px; font-size:11px; color:var(--ink-2); text-transform:uppercase;">Kargo</th>
            <th style="padding:8px 10px; font-size:11px; color:var(--ink-2); text-transform:uppercase;">Güncelleme</th>
          </tr>
        </thead>
        <tbody>${rows}</tbody>
      </table>
    </div>`;
}

function selectSellerAndProceed(element) {
  const sellerData = JSON.parse(element.getAttribute("data-seller"));
  document.getElementById("sellerSelectionDialog").close();

  // Seçili satıcıyı sanki asıl taranan oymuş gibi asıl ekrana taşı
  const newParsed = {
    title: sellerData.title,
    price: sellerData.price,
    source: sellerData.source,
    canonical_url: addAffiliateTag(sellerData.url, sellerData.source),
    image_url: sellerData.image_url,
    original_price: sellerData.original_price,
    extra_info: sellerData.extra_info,
    warnings: [],
    confidence: 100
  };

  showParsedProduct(newParsed);
}

// --- Basit A/B test altyapisi -------------------------------------------
// Gercek bir test senaryosu UYGULAMAZ (orn. buton metni degisikligi yok);
// sadece kullaniciya kalici bir "variant" (A/B) atayan ve bunu backend'e
// loglayabilen genel amacli yardimci fonksiyon.
function getABVariant(testName) {
  if (!testName) return "A";
  const key = `almadan_ab_${testName}`;
  try {
    let variant = localStorage.getItem(key);
    if (variant !== "A" && variant !== "B") {
      variant = Math.random() < 0.5 ? "A" : "B";
      localStorage.setItem(key, variant);
    }
    return variant;
  } catch (e) {
    // localStorage kapali/erisilemez (gizli sekme vb.) -- oturum boyunca
    // sabit kalmasa da her cagride hata firlatmayan bir varsayilan don.
    return "A";
  }
}

function logABVariant(testName, extra) {
  const variant = getABVariant(testName);
  try {
    api("/api/log-activity", {
      method: "POST",
      body: JSON.stringify(Object.assign({
        action: "ab_variant",
        ab_test: testName,
        ab_variant: variant,
      }, extra || {}))
    }).catch(() => {});
  } catch (e) { /* sessiz gec */ }
  return variant;
}

function saveToSearchHistory(query) {
  if (!query) return;
  const q = String(query).trim();
  if (q.length < 2 || isUrl(q)) return; // Linkleri veya çok kısa kelimeleri kaydetmeyelim

  try {
    let history = JSON.parse(localStorage.getItem("almadan_search_history") || "[]");
    history = history.filter(item => item.toLowerCase() !== q.toLowerCase());
    history.push(q);
    if (history.length > 5) {
      history.shift(); // En eskiyi çıkar
    }
    localStorage.setItem("almadan_search_history", JSON.stringify(history));
    loadRecommendations();
  } catch (e) {
    console.error("saveToSearchHistory hatası:", e);
  }
}

async function loadRecommendations() {
  const container = document.getElementById("recommendationsSection");
  const grid = document.getElementById("recommendationsGrid");
  if (!container || !grid) return;

  let history = [];
  try {
    history = JSON.parse(localStorage.getItem("almadan_search_history") || "[]");
  } catch (e) {
    history = [];
  }

  if (!history || history.length === 0) {
    container.classList.add("hidden");
    return;
  }

  container.classList.remove("hidden");
  grid.innerHTML = `
    <div class="skeleton-card"><div class="skeleton-image"></div><div class="skeleton-title"></div><div class="skeleton-price"></div></div>
    <div class="skeleton-card"><div class="skeleton-image"></div><div class="skeleton-title"></div><div class="skeleton-price"></div></div>
    <div class="skeleton-card"><div class="skeleton-image"></div><div class="skeleton-title"></div><div class="skeleton-price"></div></div>
  `;

  // csrf_token çerezi yeni sekme/oturumda henüz yazılmamış olabilir (ilk
  // sayfa yanıtıyla aynı anda ayarlanıyor, nadir bir yarış durumu) -- POST
  // öncesi kısa bir kez bekleyip tekrar dene, gereksiz konsol hatasını önle.
  const hasCsrfCookie = () => document.cookie.split("; ").some(row => row.startsWith("csrf_token="));
  if (!hasCsrfCookie()) {
    await new Promise(resolve => setTimeout(resolve, 400));
  }

  try {
    const res = await api("/api/recommendations", {
      method: "POST",
      body: JSON.stringify({ queries: history, limit: 6 }),
      signal: null
    });

    const items = (res.recommendations || []).filter(p => typeof p.price === "number" && p.price > 0);
    if (items.length === 0) {
      container.classList.add("hidden");
      return;
    }

    grid.innerHTML = items.map(p => {
      const priceStr = p.price ? `${currency.format(p.price)}` : "Fiyat bulunamadı";
      const escapedTitle = (p.product_title || "").replace(/'/g, "&#39;");
      const storeLabel = p.store ? p.store.toUpperCase() : "MAĞAZA";
      const q = encodeURIComponent(p.product_title);
      return `
        <div class="store-card" style="padding:16px; display:flex; flex-direction:column; gap:8px;">
          <div style="font-size:11px; font-weight:700; color:var(--green-ink); letter-spacing:.05em;">${storeLabel}</div>
          <div style="font-size:14px; font-weight:700; color:var(--ink); line-height:1.4; display:-webkit-box; -webkit-line-clamp:2; -webkit-box-orient:vertical; overflow:hidden; height:40px;">${escapedTitle}</div>
          <div style="font-size:16px; font-weight:800; color:var(--green-dark); margin-top:4px;">${priceStr}</div>
          <a href="/?q=${q}&auto=1" class="btn-follow" style="text-align:center; text-decoration:none; margin-top:8px; display:block;">Fiyat Karşılaştır</a>
        </div>
      `;
    }).join("");
  } catch (err) {
    // Öneriler tali bir özellik -- sessizce gizle, konsolu kirletme.
    container.classList.add("hidden");
  }
}

/* SON GÖRÜNTÜLENENLER */
const RECENTLY_VIEWED_KEY = "almadan_recently_viewed";
const RECENTLY_VIEWED_MAX = 12;

function addToRecentlyViewed(product) {
  if (!product || !product.title) return;
  try {
    let list = JSON.parse(localStorage.getItem(RECENTLY_VIEWED_KEY) || "[]");
    const key = (product.url || product.title || "").toLowerCase();
    list = list.filter((p) => (p.url || p.title || "").toLowerCase() !== key);
    list.unshift({
      title: product.title,
      price: product.price ?? product.current_price ?? null,
      source: product.source || "",
      url: product.url || product.canonical_url || "",
      image_url: product.image_url || "",
      viewed_at: new Date().toISOString(),
    });
    if (list.length > RECENTLY_VIEWED_MAX) list = list.slice(0, RECENTLY_VIEWED_MAX);
    localStorage.setItem(RECENTLY_VIEWED_KEY, JSON.stringify(list));
    renderRecentlyViewed();
  } catch (e) {
    console.error("addToRecentlyViewed hatası:", e);
  }
}

function clearRecentlyViewed() {
  localStorage.removeItem(RECENTLY_VIEWED_KEY);
  renderRecentlyViewed();
}
window.clearRecentlyViewed = clearRecentlyViewed;

function renderRecentlyViewed() {
  const section = document.getElementById("recentlyViewedSection");
  const grid = document.getElementById("recentlyViewedGrid");
  if (!section || !grid) return;

  let list = [];
  try {
    list = JSON.parse(localStorage.getItem(RECENTLY_VIEWED_KEY) || "[]");
  } catch (e) {
    list = [];
  }

  if (!list.length) {
    section.classList.add("hidden");
    grid.innerHTML = "";
    return;
  }

  section.classList.remove("hidden");
  grid.innerHTML = list.map((p) => {
    const priceStr = typeof p.price === "number" ? currency.format(p.price) : "Fiyat bilinmiyor";
    const url = p.url ? `/?q=${encodeURIComponent(p.title)}&auto=1` : "#";
    return `
      <div class="store-card" style="padding:16px; display:flex; flex-direction:column; gap:8px;">
        <div style="font-size:11px; font-weight:700; color:var(--muted); letter-spacing:.05em;">${escapeHtml((p.source || "").toUpperCase())}</div>
        <div style="font-size:14px; font-weight:700; color:var(--ink); line-height:1.4; display:-webkit-box; -webkit-line-clamp:2; -webkit-box-orient:vertical; overflow:hidden; height:40px;" title="${escapeHtml(p.title)}">${escapeHtml(p.title)}</div>
        <div style="font-size:16px; font-weight:800; color:var(--green-dark); margin-top:4px;">${priceStr}</div>
        <a href="${url}" class="btn-follow" style="text-align:center; text-decoration:none; margin-top:8px; display:block;" aria-label="${escapeHtml(p.title)} için tekrar ara">Tekrar Ara</a>
      </div>
    `;
  }).join("");
}

/* FAVORİLER (takipten bağımsız, sadece işaretleme) */
const FAVORITES_KEY = "almadan_favorites";

function getFavorites() {
  try {
    return JSON.parse(localStorage.getItem(FAVORITES_KEY) || "[]");
  } catch (e) {
    return [];
  }
}

function favoriteKey(item) {
  return (item.url || `${item.source || ""}|${item.title || ""}`).toLowerCase();
}

function isFavorite(item) {
  const key = favoriteKey(item);
  return getFavorites().some((f) => f.key === key);
}

function toggleFavoriteFromButton(btnEl) {
  if (!btnEl) return;
  let item = {};
  try {
    item = JSON.parse(decodeURIComponent(btnEl.getAttribute("data-fav-item") || "{}"));
  } catch (e) {
    return;
  }
  toggleFavorite(item, btnEl);
}
window.toggleFavoriteFromButton = toggleFavoriteFromButton;

function toggleFavorite(item, btnEl) {
  const key = favoriteKey(item);
  let favorites = getFavorites();
  const idx = favorites.findIndex((f) => f.key === key);
  if (idx >= 0) {
    favorites.splice(idx, 1);
    showToast("Favorilerden çıkarıldı.");
  } else {
    favorites.unshift({
      key,
      title: item.title,
      source: item.source || "",
      url: item.url || "",
      price: item.price ?? item.current_price ?? null,
      image_url: item.image_url || "",
      added_at: new Date().toISOString(),
    });
    if (favorites.length > 100) favorites = favorites.slice(0, 100);
    showToast("Favorilere eklendi.");
  }
  localStorage.setItem(FAVORITES_KEY, JSON.stringify(favorites));
  if (btnEl) {
    const fav = idx < 0;
    btnEl.classList.toggle("active", fav);
    btnEl.setAttribute("aria-pressed", String(fav));
    btnEl.setAttribute("aria-label", fav ? "Favorilerden çıkar" : "Favorilere ekle");
  }
}
window.toggleFavorite = toggleFavorite;

function favoriteButtonHtml(item) {
  const fav = isFavorite(item);
  const payload = encodeURIComponent(JSON.stringify({
    title: item.title || "",
    source: item.source || "",
    url: item.url || "",
    price: item.price ?? item.current_price ?? null,
    image_url: item.image_url || "",
  }));
  return `<button type="button" class="favorite-star-btn${fav ? " active" : ""}"
      data-fav-item="${payload}"
      aria-pressed="${fav}" aria-label="${fav ? "Favorilerden çıkar" : "Favorilere ekle"}"
      onclick="event.stopPropagation(); toggleFavoriteFromButton(this);">
      <i data-lucide="star"></i>
    </button>`;
}

function trackShareUtm(utmSource, utmMedium, channel) {
  try {
    const payload = JSON.stringify({ utm_source: utmSource, utm_medium: utmMedium, utm_campaign: "product_share", channel });
    if (navigator.sendBeacon) {
      navigator.sendBeacon("/api/track-share", new Blob([payload], { type: "application/json" }));
    } else {
      fetch("/api/track-share", { method: "POST", headers: { "Content-Type": "application/json" }, body: payload, keepalive: true }).catch(() => {});
    }
  } catch (e) { /* paylaşım takibi tali özellik, sessizce yut */ }
}

function shareProductWhatsApp(parsedOrProduct) {
  if (!parsedOrProduct) return;
  const title = parsedOrProduct.title || parsedOrProduct.product_title || "";
  const priceVal = parsedOrProduct.price ?? parsedOrProduct.current_price;
  const price = priceVal ? `${currency.format(Number(priceVal))}` : "Fiyat belirtilmedi";
  const store = parsedOrProduct.source ? parsedOrProduct.source.toUpperCase() : "MAĞAZA";
  const url = window.location.origin + `/?q=${encodeURIComponent(title)}&auto=1&utm_source=whatsapp&utm_medium=share`;
  const text = `Kanka, Almadan'da aradığın ürünü buldum! 🚀\n\n📦 *${title}*\n🏪 Mağaza: ${store}\n💵 En Ucuz Fiyat: ${price}\n\nDetaylar ve karşılaştırma için tıkla:\n🔗 ${url}`;
  trackShareUtm("whatsapp", "share", "whatsapp");
  window.open(`https://api.whatsapp.com/send?text=${encodeURIComponent(text)}`, "_blank");
}

let productPriceHistoryChartInstance = null;

/* ── Hafif SVG Sparkline & 30/90 Günlük Fiyat Grafiği (audit #91, #61) ──── */
function renderInlineSparklineSvg(points, width = 96, height = 28) {
  const vals = (points || []).map(p => Number(typeof p === "number" ? p : p?.price)).filter(n => Number.isFinite(n) && n > 0);
  if (vals.length < 2) return "";
  const min = Math.min(...vals);
  const max = Math.max(...vals);
  const span = max - min || 1;
  const coords = vals.map((v, i) => {
    const x = ((i / (vals.length - 1)) * (width - 6) + 3).toFixed(1);
    const y = ((height - 4) - ((v - min) / span) * (height - 8)).toFixed(1);
    return `${x},${y}`;
  }).join(" ");
  const isUp = vals[vals.length - 1] > vals[0];
  const color = isUp ? "#dc2626" : "#287a50";
  return `<span class="sparkline-chip" title="En düşük: ${escapeHtml(currency.format(min))} · En yüksek: ${escapeHtml(currency.format(max))}"><svg width="${width}" height="${height}" viewBox="0 0 ${width} ${height}" aria-hidden="true"><polyline fill="none" stroke="${color}" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" points="${coords}" /></svg><span>${vals.length}g</span></span>`;
}

async function renderPriceHistoryChart(productKey, days = 90) {
  const container = document.getElementById("parsedPriceHistoryChartContainer");
  const canvas = document.getElementById("parsedPriceHistoryChart");
  const emptyState = document.getElementById("parsedPriceHistoryEmptyState");
  const inner = document.getElementById("parsedPriceHistoryChartInner");
  if (!container || !canvas) return;

  // 30 / 90 gün geçiş düğmelerini üstte göster
  let rangeBar = document.getElementById("priceHistoryRangeBar");
  if (!rangeBar) {
    rangeBar = document.createElement("div");
    rangeBar.id = "priceHistoryRangeBar";
    rangeBar.style.cssText = "display:flex;gap:6px;align-items:center;margin-bottom:8px;";
    container.prepend(rangeBar);
  }
  rangeBar.innerHTML = [30, 90].map(d =>
    `<button type="button" class="discover-mod-tab ${days === d ? "active" : ""}" style="padding:4px 10px;font-size:11.5px;" onclick="renderPriceHistoryChart(${inlineJsArg(productKey)}, ${d})">Son ${d} Gün</button>`
  ).join("");

  try {
    const res = await api(`/api/products/price-history?product_key=${encodeURIComponent(productKey)}&days=${encodeURIComponent(days)}`, { signal: null, timeoutMs: 12000 });
    const history = res.history || [];

    if (history.length === 0) {
      container.classList.remove("hidden");
      if (emptyState) emptyState.classList.remove("hidden");
      if (inner) inner.classList.add("hidden");
      return;
    }

    container.classList.remove("hidden");
    if (emptyState) emptyState.classList.add("hidden");
    if (inner) inner.classList.remove("hidden");
    await ensureChartJs();

    // Tarihe göre sıralayalım
    history.sort((a, b) => new Date(a.seen_at) - new Date(b.seen_at));

    // "Geçmişte en ucuz ne zamandı" -- gerçek fiyat geçmişinden en düşük fiyat + tarihi
    const lowestInfo = document.getElementById("priceHistoryLowestInfo");
    if (lowestInfo) {
      const withPrice = history.filter(h => typeof h.price === "number");
      if (withPrice.length) {
        const lowest = withPrice.reduce((min, h) => (h.price < min.price ? h : min), withPrice[0]);
        const dateLabel = lowest.seen_at
          ? new Intl.DateTimeFormat("tr-TR", { day: "2-digit", month: "short", year: "numeric" }).format(new Date(lowest.seen_at))
          : "";
        lowestInfo.textContent = dateLabel
          ? `📉 Geçmişte en ucuz: ${currency.format(lowest.price)} (${dateLabel})`
          : `📉 Geçmişte en ucuz: ${currency.format(lowest.price)}`;
      } else {
        lowestInfo.textContent = "";
      }
    }

    const labels = history.map(h => {
      if (!h.seen_at) return "İlk Kayıt";
      return new Intl.DateTimeFormat("tr-TR", {
        day: "2-digit",
        month: "short",
      }).format(new Date(h.seen_at));
    });
    const prices = history.map(h => h.price);

    if (productPriceHistoryChartInstance) {
      productPriceHistoryChartInstance.destroy();
    }

    const ctx = canvas.getContext("2d");
    productPriceHistoryChartInstance = new Chart(ctx, {
      type: 'line',
      data: {
        labels: labels,
        datasets: [{
          label: 'Fiyat',
          data: prices,
          borderColor: '#287a50',
          backgroundColor: 'rgba(40, 122, 80, 0.1)',
          borderWidth: 2,
          tension: 0.3,
          fill: true,
          pointBackgroundColor: '#287a50',
          pointRadius: 3
        }]
      },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        plugins: {
          legend: { display: false },
          tooltip: {
            callbacks: {
              label: function(context) {
                return `${currency.format(context.parsed.y)}`;
              }
            }
          }
        },
        scales: {
          x: {
            grid: { display: false },
            ticks: { font: { size: 10 } }
          },
          y: {
            ticks: {
              font: { size: 10 },
              callback: function(val) {
                return `₺${val}`;
              }
            }
          }
        }
      }
    });
  } catch (err) {
    console.error("renderPriceHistoryChart hatası:", err);
    container.classList.add("hidden");
  }
}

window.runTextProductSearch = runTextProductSearch;
