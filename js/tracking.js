/* ============================================================
   ICEN Medical Equipment Limited - Conversion tracking
   Reports the two actions that actually matter to GA4:
     1. whatsapp_click  - any click on a wa.me link
     2. generate_lead   - arrival on /thank-you.html (form submitted)
   Also rewrites the WhatsApp prefill text (see section 0) so a new
   chat arrives already naming the product and page it came from.
   Loaded on every page. Requires the GA snippet in <head>.
   ============================================================ */
(function () {
  "use strict";

  function send(name, params) {
    if (typeof window.gtag === "function") {
      window.gtag("event", name, params);
    }
  }

  function placementOf(a) {
    if (a.classList && a.classList.contains("whatsapp-float")) return "floating_button";
    if (a.closest && a.closest("footer")) return "footer";
    if (a.closest && a.closest(".seo-links")) return "related_links";
    if (a.classList && a.classList.contains("btn")) return "inline_button";
    return "inline_link";
  }

  function modelOnPage() {
    var h1 = document.querySelector("main h1") || document.querySelector("h1");
    var t = h1 ? (h1.textContent || "").trim() : "";
    return t.replace(/\s+/g, " ").slice(0, 80);
  }

  /* ---- 0. WhatsApp prefill -------------------------------------------------
     Every wa.me link in the static HTML carries the same generic sentence, so a
     new chat arrives with no clue which product or page started it. Rewriting
     ?text= here fixes all 304 links at once without touching 142 HTML files.
     Script is deferred, so the links already exist. The href a visitor copies
     or shares therefore carries the reference too.
     Links whose sentence was written on purpose (the two form states on
     /contact) keep their own wording and only get the page reference appended. */
  var GENERIC_TEXT = "Hello I inquire about medical equipment quotation";

  function pageLabel() {
    var t = (document.title || "").split("|")[0].trim();
    if (!t) {
      var h1 = document.querySelector("main h1") || document.querySelector("h1");
      t = h1 ? (h1.textContent || "").trim() : "";
    }
    t = t.replace(/\s+/g, " ");
    /* "Mindray Medical Equipment Supplier" reads badly as the object of
       "interested in", so the trailing role noun is dropped. */
    t = t.replace(/\s+supplier$/i, "");
    if (t.length > 62) {
      t = t.slice(0, 62).replace(/\s+\S*$/, "") + "\u2026";
    }
    return t;
  }

  function prefillWhatsApp() {
    var label = pageLabel();
    var path = location.pathname.replace(/index\.html$/, "").replace(/\.html$/, "");
    var ref = " (page: " + path + ")";
    /* Only pages that are actually about one subject use their title. Top-level
       pages (/, /products, /about, /contact) carry a site-level title such as
       "Medical Equipment Supplier for Hospitals", which reads badly after
       "I am interested in" - those fall back to a plain request instead. */
    var deepEnough = path.split("/").filter(Boolean).length >= 2;
    var links = document.querySelectorAll('a[href*="wa.me/"]');
    for (var i = 0; i < links.length; i++) {
      var a = links[i];
      var href = a.getAttribute("href") || "";
      var base = href.match(/^(https:\/\/wa\.me\/\d+)/);
      if (!base) continue;
      var tm = href.match(/[?&]text=([^&]*)/);
      var old = "";
      if (tm) {
        try { old = decodeURIComponent(tm[1]); } catch (err) { old = ""; }
      }
      var msg;
      if (old && old.indexOf(GENERIC_TEXT) !== 0) {
        msg = old + ref;
      } else if (deepEnough && label && !/^ICEN\b/i.test(label)) {
        msg = "Hello ICEN, I am interested in " + label + ref;
      } else {
        msg = "Hello ICEN, I would like a quotation for medical equipment" + ref;
      }
      if (msg.length > 200) msg = msg.slice(0, 197) + "...";
      a.setAttribute("href", base[1] + "?text=" + encodeURIComponent(msg));
    }
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", prefillWhatsApp);
  } else {
    prefillWhatsApp();
  }

  /* ---- 1. WhatsApp clicks ------------------------------------------------
     Event delegation, so it also covers links added later. Capture phase so the
     hit is registered before the browser leaves the page. */
  document.addEventListener("click", function (e) {
    var a = e.target && e.target.closest ? e.target.closest('a[href*="wa.me/"]') : null;
    if (!a) return;
    var href = a.getAttribute("href") || "";
    var num = (href.match(/wa\.me\/([0-9]+)/) || [])[1] || "";
    send("whatsapp_click", {
      link_domain: "wa.me",
      whatsapp_number: num,
      page_path: location.pathname,
      page_title: document.title,
      product: modelOnPage(),
      link_placement: placementOf(a),
      link_text: (a.textContent || "").trim().replace(/\s+/g, " ").slice(0, 60)
    });
  }, true);

  /* ---- 2. Inquiry form submitted ----------------------------------------
     The form redirects to /thank-you.html?name=..&company=..&country=..&product=..
     so the query string doubles as proof that a submit just happened - a direct
     visit to the page fires nothing. */
  if (/\/thank-you\.html$/.test(location.pathname)) {
    var p = new URLSearchParams(location.search);
    var keys = ["name", "company", "country", "product"];
    var came = keys.some(function (k) { return p.get(k); });
    if (came) {
      send("generate_lead", {
        method: "inquiry_form",
        product: p.get("product") || "",
        country: p.get("country") || "",
        company: p.get("company") || ""
      });
    }
  }
})();
