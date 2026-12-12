/* Almadan çerez onayı (#83).
 * - Reklam/ölçüm çerezleri varsayılan olarak KAPALI (Google Consent Mode v2:
 *   ad_storage / ad_user_data / ad_personalization / analytics_storage = denied).
 * - Onay verilmeden AdSense yalnızca kişiselleştirilmemiş reklam ister.
 * - Seçim localStorage'da saklanır; footer'daki "Çerez tercihleri" bağlantısı
 *   (data-consent-open) bandı yeniden açar.
 * Bu dosya adsbygoogle.js'den ÖNCE yüklenmelidir.
 */
(function () {
  "use strict";
  var KEY = "almadan_consent_v1";
  var choice = null;
  try { choice = localStorage.getItem(KEY); } catch (e) { /* gizli mod: seçim kalıcı olmaz */ }

  window.dataLayer = window.dataLayer || [];
  function gtag() { window.dataLayer.push(arguments); }
  var granted = choice === "all";
  var state = granted ? "granted" : "denied";
  gtag("consent", "default", {
    ad_storage: state,
    ad_user_data: state,
    ad_personalization: state,
    analytics_storage: state,
    wait_for_update: 500
  });
  window.adsbygoogle = window.adsbygoogle || [];
  if (!granted) window.adsbygoogle.requestNonPersonalizedAds = 1;

  function save(value) {
    try { localStorage.setItem(KEY, value); } catch (e) { /* yok say */ }
    var s = value === "all" ? "granted" : "denied";
    gtag("consent", "update", { ad_storage: s, ad_user_data: s, ad_personalization: s, analytics_storage: s });
    window.adsbygoogle.requestNonPersonalizedAds = value === "all" ? 0 : 1;
  }

  function showBanner() {
    if (document.getElementById("almadanConsent")) return;
    var box = document.createElement("div");
    box.id = "almadanConsent";
    box.setAttribute("role", "dialog");
    box.setAttribute("aria-live", "polite");
    box.setAttribute("aria-label", "Çerez tercihleri");
    box.style.cssText = "position:fixed;left:12px;right:12px;bottom:12px;z-index:2147483000;max-width:560px;margin:0 auto;" +
      "background:#121412;color:#f7f8f5;border-radius:14px;padding:14px 16px;box-shadow:0 10px 30px rgba(0,0,0,.35);" +
      "font:14px/1.45 'DM Sans',system-ui,sans-serif;";
    box.innerHTML =
      '<p style="margin:0 0 10px;">Siteyi çalıştırmak için zorunlu çerezler kullanıyoruz. İzin verirsen Google reklamları ' +
      'ilgi alanına göre kişiselleştirilebilir. <a href="/gizlilik" style="color:#d9ef57;">Ayrıntılar</a></p>' +
      '<div style="display:flex;gap:8px;flex-wrap:wrap;justify-content:flex-end;">' +
      '<button type="button" data-c="essential" style="font:inherit;font-weight:700;padding:9px 14px;border-radius:10px;border:1px solid #5a625a;background:transparent;color:#f7f8f5;cursor:pointer;">Yalnızca zorunlu</button>' +
      '<button type="button" data-c="all" style="font:inherit;font-weight:700;padding:9px 14px;border-radius:10px;border:0;background:#287a50;color:#fff;cursor:pointer;">Tümünü kabul et</button>' +
      "</div>";
    box.addEventListener("click", function (ev) {
      var t = ev.target && ev.target.getAttribute && ev.target.getAttribute("data-c");
      if (!t) return;
      save(t);
      box.parentNode && box.parentNode.removeChild(box);
    });
    document.body.appendChild(box);
    var first = box.querySelector("button");
    if (first) first.focus({ preventScroll: true });
  }

  function init() {
    if (!choice) showBanner();
    document.addEventListener("click", function (ev) {
      var el = ev.target && ev.target.closest ? ev.target.closest("[data-consent-open]") : null;
      if (el) { ev.preventDefault(); showBanner(); }
    });
  }
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", init);
  else init();
})();
