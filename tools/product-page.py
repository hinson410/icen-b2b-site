#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
product-page.py - ICEN 产品详情页 数据 -> 页面 生成器

用法:
  # 1. 把现有页面抽成数据模板（用于学习格式 / 改造老页）
  python tools/product-page.py extract products/anesthesia/a5-anesthesia-system.html

  # 2. 用数据渲染页面（默认只打印，加 --write 才落盘）
  python tools/product-page.py render new-product.json
  python tools/product-page.py render new-product.json --write

  # 3. 校验一份数据是否合规（禁用语 / 长度 / 结构 / 图片是否存在）
  python tools/product-page.py check new-product.json

  # 4. 回归自检：用现有线上页反向验证模板是否零差异
  python tools/product-page.py roundtrip

设计要点:
  - 页面 = 共享外壳(header/nav/footer/scripts) + 3 个可变槽位(head meta / JSON-LD / main)
  - 外壳从"供体页"逐字节继承，所以全站改 nav 之后重跑即可自动同步
  - main 在源文件里是单行零换行，因此拼接无空白歧义
"""
import io, os, re, sys, json, argparse, html

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SITE = "https://icenmedical.com"
DEFAULT_DONOR = "products/veterinary/bc-2800-vet-hematology-analyzer.html"

CAT_ANCHOR = {
    "anesthesia": "anesthesia",
    "clinical-laboratory": "clinical-lab",
    "hematology-laboratory": "hematology",
    "monitoring": "monitoring",
    "patient-monitors": "patient-monitors",
    "radiology": "radiology",
    "ultrasound": "ultrasound",
    "ventilators": "icu-ventilation",
    "veterinary": "veterinary",
    "veterinary-surgery": "veterinary-surgery",
}

WA = ("https://wa.me/8618702023430?text=Hello%20I%20inquire%20about%20medical%20"
      "equipment%20quotation")

# 全站常量（roundtrip 会验证这些在现有页面上确实一致）
ORG = {
    "@context": "https://schema.org", "@type": "Organization",
    "name": "ICEN Medical Equipment Limited", "url": "https://icenmedical.com",
    "logo": "https://icenmedical.com/assets/icen-logo.png",
    "email": "icen001@icenteco.com",
    "telephone": ["+86 187 0202 3430", "+86 139 2872 8914", "+86 020 3775 9153"],
    "address": {"@type": "PostalAddress",
                "streetAddress": "Room 1606-1607, Building B, Xinghe Dongyuehui, "
                                 "Huangge Town, Nansha District",
                "addressLocality": "Guangzhou", "addressRegion": "Guangdong",
                "addressCountry": "CN"},
    "sameAs": ["https://gzicenteco.en.made-in-china.com/",
               "https://icenmed.en.alibaba.com/",
               "https://icenmedical.en.alibaba.com/",
               "https://www.facebook.com/icenteco/",
               "https://www.tiktok.com/@icenmedical"],
}

PRODUCT_DESC = ('{name} is supplied by ICEN for hospital use. ICEN supports '
                'international supply, configuration and documentation. Confirm '
                'final configuration and market authorization before purchase.')

ENTITY_TAIL = ('ICEN supplies selected professional medical equipment. Product '
               'availability and market authorization vary by country.')

FEATURE_INTRO = ('Specifications below are presented from the current ICEN product '
                 'catalog. Confirm final configuration and technical documents with '
                 'our team before purchase.')

CTA_HEAD = "Need a quotation or product configuration?"
CTA_TEXT = ('Send the model, estimated quantity, destination market and required '
            'configuration - our export team will reply with availability, '
            'documentation and pricing.')


def unesc(s):
    """结构体数据里放裸字符，HTML 里放实体；JSON-LD 用这个函数还原。"""
    return html.unescape(s or "")


# ---------------------------------------------------------------- schema helpers
SKIP_SPEC_LABELS = {"brand", "model", "category"}
_DROP_LABEL = re.compile(r"^(specification note|note\b|model naming\b)", re.I)


def norm_mpn(v):
    """型号单元格若写成「型号（说明）」，只取型号部分。"""
    return (v or "").split(" (")[0].strip() or (v or "").strip()


def is_internal_note(label):
    """给编辑看的备注不进结构化数据。"""
    s = (label or "").strip()
    return bool(_DROP_LABEL.match(s)) or s.lower().endswith("- flag")


def read(path):
    with io.open(path, encoding="utf-8", newline="") as f:
        return f.read()


def write_crlf(path, text):
    d = os.path.dirname(path)
    if d and not os.path.isdir(d):
        os.makedirs(d)
    with io.open(path, "w", encoding="utf-8", newline="") as f:
        f.write(text.replace("\r\n", "\n").replace("\n", "\r\n"))


# ---------------------------------------------------------------- extract
def _one(pat, text, what, flags=re.S):
    m = re.search(pat, text, flags)
    if not m:
        raise ValueError("解析失败: 找不到 %s" % what)
    return m


def _links(block):
    return [{"href": h, "text": t.strip()}
            for h, t in re.findall(r'<a href="([^"]*)">([^<]*)</a>', block)]


def extract(path):
    t = read(path)
    raw_main = _one(r"<main\b.*?</main>", t, "main").group(0)
    # 老页面 main 内有标签间换行；解析前把"纯空白处"归一，不改动文本内容
    main = re.sub(r">\s+<", "><", raw_main)
    d = {}

    # ---- head
    d["title"] = _one(r"<title>([^<]*)</title>", t, "title").group(1)
    d["description"] = _one(r'<meta content="([^"]*)" name="description"/>', t, "description").group(1)
    canon = _one(r'<link href="(https://icenmedical\.com/products/[^"]*)" rel="canonical"/>', t, "canonical").group(1)
    d["image"] = _one(r'<meta content="([^"]*)" property="og:image"/>', t, "og:image").group(1)
    d["image_alt"] = _one(r'<meta content="([^"]*)" property="og:image:alt"/>', t, "og:image:alt").group(1)
    m2 = re.search(r'"@type":"Product".*?"image":\["([^"]*)"\]', t, re.S)
    d["schema_image"] = m2.group(1) if m2 else None

    # ---- 身份
    slug = canon[len(SITE + "/products/"):]
    d["category"] = slug.split("/")[0]
    d["slug"] = slug.split("/")[1]
    d["name"] = _one(r"<h1>([^<]*)</h1>", main, "h1").group(1)
    d["type_label"] = _one(r'<span class="eyebrow">([^<]*)</span><h1>', main, "eyebrow").group(1)
    # 品类既可能是纯文本 <span>，也可能已是独立品类页链接 <a href="/products/<cat>/">
    _bcm = _one(r'<div class="breadcrumb">.*?<a href="/products">\s*Products\s*</a>\s*<span>/\s*</span>\s*'
                r'(?:<a href="/products/[^"]*/">([^<]*)</a>|<span>([^<]*)</span>)',
                main, "breadcrumb category")
    d["category_label"] = (_bcm.group(1) or _bcm.group(2)).strip()
    em = _one(r"<strong>Brand:</strong>(.*?)<strong>Model:</strong>(.*?)<br/>",
              main, "brand/model")
    d["brand"] = re.sub(r"(?:&nbsp;|&middot;|·|\s)+$", "", em.group(1).strip())
    d["model"] = em.group(2).strip()

    # ---- hero
    im = _one(r'<div class="product-image-panel">\s*<img\b[^>]*>', main, "hero img")
    _tag = im.group(0)
    _at = dict(re.findall(r'([a-z-]+)="([^"]*)"', _tag))
    # 属性顺序不固定：fetchpriority / decoding 可能出现在 alt 前后，按名取值
    d["hero_img_alt"] = _at.get("alt", "")
    d["hero_loading"] = _at.get("loading", "eager")
    d["hero_src"] = _at.get("src", "")
    d["hero_fetchpriority"] = _at.get("fetchpriority")
    d["lead"] = _one(r'<p class="lead">(.*?)</p>', main, "lead").group(1)
    # 第二按钮：WhatsApp / 产品视频 / 无
    d["hero_wa"] = ('href="https://wa.me/' in main.split('class="product-actions"')[1][:600])
    hv = re.search(r'<a class="btn btn-outline" href="([^"]+)" rel="noopener noreferrer" '
                   r'target="_blank">Watch Product Video</a>', main)
    d["hero_video"] = hv.group(1) if hv else None

    # ---- overview
    ov = _one(r'<h2>([^<]*)</h2>((?:<p>.*?</p>)+)</div><div><div class="seo-panel">',
              main, "overview")
    d["overview_heading"] = ov.group(1)
    d["overview"] = re.findall(r"<p>(.*?)</p>", ov.group(2), re.S)

    # ---- panels
    d["applications"] = re.findall(
        r"<li>(.*?)</li>",
        _one(r'<h3>Applications</h3><ul>(.*?)</ul>', main, "applications").group(1), re.S)
    d["audience"] = re.findall(
        r"<li>(.*?)</li>",
        _one(r'<h3>Who is this product for\?</h3><ul>(.*?)</ul>', main, "audience").group(1), re.S)

    # ---- features
    fg = _one(r'<div class="feature-grid">(.*?)</div></div></section>', main, "feature-grid").group(1)
    d["features"] = [p for _, p in re.findall(
        r'<div class="feature-card"><span class="feature-num">(\d+)</span><p>(.*?)</p></div>',
        fg, re.S)]

    # ---- specs
    sp = _one(r'<table class="spec-table">(.*?)</table>', main, "spec table").group(1)
    d["specs"] = [[a, b] for a, b in re.findall(r"<tr><th>(.*?)</th><td>(.*?)</td></tr>", sp, re.S)]
    d["spec_heading"] = _one(r'<h2>([^<]*)</h2><table class="spec-table">', main, "spec heading").group(1)

    # ---- scope
    sc = _one(r"<strong>([^<]*)</strong><p>(.*?)</p><div class=\"seo-links\">", main, "scope")
    d["scope_label"], d["scope_text"] = sc.group(1), sc.group(2)

    # ---- 两个 seo-links 块 + related_extra
    blocks = re.findall(r'<div class="seo-links">(.*?)</div>', main, re.S)
    d["related"] = _links(blocks[0]) if blocks else []
    d["related2"] = _links(blocks[1]) if len(blocks) > 1 else []
    ex = re.search(r'</div><a href="([^"]*)">([^<]*)</a></div></section>'
                   r'<section class="cta-band">', main)
    d["related_extra"] = {"href": ex.group(1), "text": ex.group(2)} if ex else None

    # ---- faq
    fq = _one(r'<div class="faq-grid">(.*?)</div></div></section>', main, "faq-grid").group(1)
    d["faq"] = [[q, a] for q, a in re.findall(
        r"<details><summary>(.*?)</summary><p>(.*?)</p></details>", fq, re.S)]
    d["faq_heading"] = _one(r'<span class="eyebrow">FAQ</span><h2>([^<]*)</h2>',
                            main, "faq heading").group(1)

    # ---- Product schema 自带描述（部分页面没有 Product 结构化数据）
    pm = re.search(r'"@type":"Product".*?"description":"(.*?)"', t, re.S)
    if pm:
        try:
            d["product_desc"] = json.loads('"' + pm.group(1) + '"')
        except ValueError:
            d["product_desc"] = pm.group(1)
    else:
        d["product_desc"] = None

    # ---- 常量回读（用于 roundtrip 校验常量是否全站一致）
    d["_const"] = {
        "cta_heading": _one(r'<section class="cta-band"><div class="container"><h2>(.*?)</h2>',
                            main, "cta heading").group(1),
        "cta_text": _one(r'</h2><p>(.*?)</p><div class="actions">', main, "cta text").group(1),
        "feature_intro": _one(r'<h2>Selected Product Highlights</h2><p>(.*?)</p>',
                              main, "feature intro").group(1),
        "entity_tail": _one(r"<br/>(.*?)</div>", main, "entity tail").group(1),
    }
    return d


# ---------------------------------------------------------------- render
def render_main(d):
    name = d["name"]
    q_attrs = 'data-product="%s"' % name
    quote = '<a class="btn btn-primary" href="/contact" %s>Request a Quote</a>' % q_attrs
    quote_soft = ('<a class="btn btn-soft" href="/contact" %s>Request a Quote</a>' % q_attrs)
    wa = ('<a class="btn btn-outline" href="%s" rel="noopener noreferrer" '
          'target="_blank">WhatsApp</a>' % WA)
    if d.get("hero_video"):
        second = ('<a class="btn btn-outline" href="%s" rel="noopener noreferrer" '
                  'target="_blank">Watch Product Video</a>' % d["hero_video"])
    elif d.get("hero_wa") is False:
        second = ""
    else:
        second = wa

    o = ['<main>']

    # 1 hero
    o.append('<section class="product-hero section"><div class="container">')
    o.append('<div class="breadcrumb"><a href="/">Home</a><span>/</span>'
             '<a href="/products">Products</a><span>/</span>'
             '<a href="/products/%s/">%s</a>'
             '<span>/</span><span>%s</span></div>'
             % (d["category"], d["category_label"], name))
    o.append('<div class="product-hero-grid"><div class="product-image-panel">')
    _fp = (' fetchpriority="%s"' % d["hero_fetchpriority"]) if d.get("hero_fetchpriority") else ''
    o.append('<img%s alt="%s" loading="%s" src="%s"/>'
             % (_fp, d["hero_img_alt"], d.get("hero_loading", "eager"), d["hero_src"]))
    o.append('</div><div class="product-hero-copy">')
    o.append('<span class="eyebrow">%s</span><h1>%s</h1><p class="lead">%s</p>'
             % (d["type_label"], name, d["lead"]))
    o.append('<div class="product-actions">%s%s</div>' % (quote, second))
    o.append('<div class="entity-note"><strong>Brand:</strong> %s &middot; '
             '<strong>Model:</strong> %s<br/>%s</div>'
             % (d["brand"], d["model"], ENTITY_TAIL))
    o.append('</div></div></div></section>')

    # 2 overview
    o.append('<section class="section soft"><div class="container two-col-seo"><div>')
    o.append('<span class="eyebrow">Product Overview</span><h2>%s</h2>' % d["overview_heading"])
    o.append("".join("<p>%s</p>" % p for p in d["overview"]))
    o.append('</div><div>')
    o.append('<div class="seo-panel"><h3>Applications</h3><ul>%s</ul></div>'
             % "".join("<li>%s</li>" % x for x in d["applications"]))
    o.append('<div class="seo-panel"><h3>Who is this product for?</h3><ul>%s</ul></div>'
             % "".join("<li>%s</li>" % x for x in d["audience"]))
    o.append('</div></div></section>')

    # 3 features
    o.append('<section class="section"><div class="container"><div class="section-title">')
    o.append('<span class="eyebrow">Key Features</span><h2>Selected Product Highlights</h2>')
    o.append('<p>%s</p></div><div class="feature-grid">' % FEATURE_INTRO)
    for i, f in enumerate(d["features"], 1):
        o.append('<div class="feature-card"><span class="feature-num">%02d</span><p>%s</p></div>'
                 % (i, f))
    o.append('</div></div></section>')

    # 4 specs
    o.append('<section class="section soft"><div class="container narrow-content">')
    o.append('<span class="eyebrow">Technical Specifications</span><h2>%s</h2>'
             % d["spec_heading"])
    o.append('<table class="spec-table">')
    for th, td in d["specs"]:
        o.append("<tr><th>%s</th><td>%s</td></tr>" % (th, td))
    o.append('</table></div></section>')

    # 5 scope + seo-links 1
    o.append('<section class="section"><div class="container narrow-content"><strong>%s</strong>'
             '<p>%s</p><div class="seo-links">' % (d["scope_label"], d["scope_text"]))
    for l in d["related"]:
        o.append('<a href="%s">%s</a>' % (l["href"], l["text"]))
    o.append('</div></div></section>')

    # 6 faq
    o.append('<section class="section soft"><div class="container faq-wrap">'
             '<div class="section-title"><span class="eyebrow">FAQ</span><h2>%s</h2></div>'
             '<div class="faq-grid">' % d["faq_heading"])
    for q, a in d["faq"]:
        o.append("<details><summary>%s</summary><p>%s</p></details>" % (q, a))
    o.append('</div></div></section>')

    # 7 related
    o.append('<section class="section soft"><div class="container narrow-content">'
             '<span class="eyebrow">Related Products</span>'
             '<h2>Related products and resources</h2><div class="seo-links">')
    for l in d["related2"]:
        o.append('<a href="%s">%s</a>' % (l["href"], l["text"]))
    o.append("</div>")
    if d.get("related_extra"):
        o.append('<a href="%s">%s</a>' % (d["related_extra"]["href"],
                                          d["related_extra"]["text"]))
    o.append('</div></section>')

    # 8 cta
    o.append('<section class="cta-band"><div class="container"><h2>%s</h2><p>%s</p>'
             '<div class="actions">%s%s</div></div></section>'
             % (CTA_HEAD, CTA_TEXT, quote_soft, second))
    o.append('</main>')
    return "".join(o)


def render_head(d):
    url = "%s/products/%s/%s" % (SITE, d["category"], d["slug"])
    t, de = d["title"], d["description"]
    img = d["image"]
    p = ['<meta charset="utf-8"/>',
         '<meta content="index,follow,max-image-preview:large,max-snippet:-1,'
         'max-video-preview:-1" name="robots"/>',
         '<meta content="ICEN Medical Equipment Limited" property="og:site_name"/>',
         '<meta content="website" property="og:type"/>',
         '<meta content="%s" property="og:url"/>' % url,
         '<meta content="%s" property="og:title"/>' % t,
         '<meta content="%s" property="og:description"/>' % de,
         '<meta content="%s" property="og:image"/>' % img,
         '<meta content="1200" property="og:image:width"/>',
         '<meta content="630" property="og:image:height"/>',
         '<meta content="%s" property="og:image:alt"/>' % d["image_alt"],
         '<meta content="summary_large_image" name="twitter:card"/>',
         '<meta content="%s" name="twitter:title"/>' % t,
         '<meta content="%s" name="twitter:description"/>' % de,
         '<meta content="%s" name="twitter:image"/>' % img,
         '<meta content="width=device-width, initial-scale=1" name="viewport"/>',
         "<title>%s</title>" % t,
         '<meta content="%s" name="description"/>' % de,
         '<link href="/assets/icen-favicon-48.png" rel="icon" sizes="48x48" type="image/png"/>',
         '<link href="/assets/icen-favicon-96.png" rel="icon" sizes="96x96" type="image/png"/>',
         '<link href="/assets/icen-favicon-96.png" rel="apple-touch-icon"/>',
         '<link href="/css/fonts.css" rel="stylesheet"/>',
         '<link as="font" crossorigin="" href="/assets/fonts/inter-subset.woff2" '
         'rel="preload" type="font/woff2"/>',
         '<link href="/css/style.css" rel="stylesheet"/>',
         '<link href="/css/seo.css" rel="stylesheet"/>',
         '<link href="%s" rel="canonical"/>' % url]
    return "".join(p)


def _jd(obj):
    return json.dumps(obj, ensure_ascii=False, separators=(",", ":"))


def render_schema(d):
    url = "%s/products/%s/%s" % (SITE, d["category"], d["slug"])
    cat_url = "%s/products/%s/" % (SITE, d["category"])
    bc = {"@context": "https://schema.org", "@type": "BreadcrumbList", "itemListElement": [
        {"@type": "ListItem", "position": 1, "name": "Home", "item": "https://icenmedical.com/"},
        {"@type": "ListItem", "position": 2, "name": "Products",
         "item": "https://icenmedical.com/products"},
        {"@type": "ListItem", "position": 3, "name": unesc(d["category_label"]),
          "item": cat_url},
        {"@type": "ListItem", "position": 4, "name": unesc(d["name"]), "item": url},
    ]}
    prod = {"@context": "https://schema.org", "@type": "Product",
            "name": unesc(d["name"]),
            "image": [d.get("schema_image") or (SITE + d["hero_src"])],
            "category": unesc(d["type_label"]),
            "description": d.get("product_desc") or PRODUCT_DESC.format(name=unesc(d["name"])),
            "brand": {"@type": "Brand", "name": unesc(d["brand"])},
            "url": url}
    # 型号级标识与逐项规格，全部来自本页规格表，不引入新事实
    model_cell = next((unesc(td) for th, td in d["specs"]
                       if unesc(th).strip().lower() == "model"), "")
    mpn = norm_mpn(model_cell or unesc(d["model"]))
    prod["mpn"] = mpn
    prod["sku"] = mpn
    prod["manufacturer"] = {"@type": "Organization", "name": unesc(d["brand"])}
    props = []
    for th, td in d["specs"]:
        label = unesc(th)
        if label.strip().lower() in SKIP_SPEC_LABELS or is_internal_note(label):
            continue
        props.append({"@type": "PropertyValue", "name": label, "value": unesc(td)})
    if props:
        prod["additionalProperty"] = props
    faq = {"@context": "https://schema.org", "@type": "FAQPage", "mainEntity": [
        {"@type": "Question", "name": unesc(q),
         "acceptedAnswer": {"@type": "Answer", "text": unesc(a)}} for q, a in d["faq"]]}
    return ("<!-- schema:faqpage -->\r\n"
            '<script type="application/ld+json">%s</script>'
            '<script type="application/ld+json">%s</script>'
            '<script type="application/ld+json">%s</script>'
            '<script type="application/ld+json">%s</script>'
            % (_jd(ORG), _jd(bc), _jd(prod), _jd(faq)))


def render_page(d, donor_path):
    shell = read(donor_path)

    hs = shell.index('<meta charset="utf-8"/>')
    he = shell.index('rel="canonical"/>', hs) + len('rel="canonical"/>')
    si = shell.index("<!-- schema")
    se = shell.index("</head>")
    ms = None
    mm = re.search(r"<main\b.*?</main>", shell, re.S)
    ms, me = mm.start(), mm.end()

    assert hs < he < si < se < ms, "外壳区块顺序异常"
    return (shell[:hs] + render_head(d) + shell[he:si] + render_schema(d)
            + shell[se:ms] + render_main(d) + shell[me:])


# ---------------------------------------------------------------- check
BANNED = ["FDA", "harmonic", "Harmonic", "gamma", "Gamma", "HDMI"]


def check(d, verbose=True):
    errs, warns = [], []

    def e(m):
        errs.append(m)

    def w(m):
        warns.append(m)

    for k in ("slug", "category", "name", "brand", "model", "title", "description",
              "type_label", "lead", "hero_src", "hero_img_alt", "image", "image_alt",
              "overview_heading", "spec_heading", "scope_label", "scope_text", "faq_heading"):
        if not d.get(k):
            e("缺少字段: %s" % k)

    if d.get("category") not in CAT_ANCHOR:
        e("未知品类: %s（可选: %s）" % (d.get("category"), ", ".join(sorted(CAT_ANCHOR))))

    # 结构
    if len(d.get("overview") or []) != 3:
        e("overview 必须是 3 段，当前 %d" % len(d.get("overview") or []))
    for k, n in (("applications", 4), ("audience", 4), ("features", 6), ("faq", 6)):
        v = d.get(k) or []
        if len(v) != n:
            e("%s 必须是 %d 条，当前 %d" % (k, n, len(v)))
    if len(d.get("related") or []) != 4:
        e("related 必须是 4 条，当前 %d" % len(d.get("related") or []))
    if len(d.get("related2") or []) != 4:
        e("related2 必须是 4 条，当前 %d" % len(d.get("related2") or []))
    nsp = len(d.get("specs") or [])
    if nsp < 8:
        e("specs 少于 8 行（%d），页面会偏薄" % nsp)

    # SEO 长度
    if len(d.get("title", "")) > 60:
        w("title %d 字符，超过 60" % len(d["title"]))
    dl = len(d.get("description", ""))
    if dl > 155:
        w("description %d 字符，超过 155" % dl)
    if dl < 70:
        w("description 仅 %d 字符，偏短" % dl)
    if len(d.get("lead", "")) < 80:
        w("lead 仅 %d 字符，建议 120-200" % len(d["lead"]))

    # 禁用语
    blob = json.dumps(d, ensure_ascii=False)
    for b in BANNED:
        if b in blob:
            e("禁用词命中: %s" % b)

    # 硬编码型号数量
    alltext = " ".join([d.get("title", ""), d.get("description", ""), d.get("lead", "")] +
                       (d.get("overview") or []) + (d.get("features") or []) +
                       [a for _, a in (d.get("specs") or [])])
    for m in re.finditer(r"\b\d{2,3}\+? (?:models|sedan|products)\b", alltext):
        e("疑似硬编码型号数量: %s" % m.group(0))

    # 英式拼写（站点规范为美式）
    for bm in re.finditer(r"\b(colour|catalogue|centre|programme|analyse|optimis\w*|"
                          r"metre|organis\w*|haem\w*)\b", blob, re.I):
        w("英式拼写: %s" % bm.group(0))

    # 图片存在性
    for key in ("hero_src", "image"):
        p = d.get(key, "")
        if p.startswith("/"):
            fp = os.path.join(REPO, p.lstrip("/").replace("/", os.sep))
            if not os.path.isfile(fp):
                e("图片不存在: %s" % p)

    # 相关链接目标存在性
    for l in (d.get("related") or []) + (d.get("related2") or []) + \
             ([d["related_extra"]] if d.get("related_extra") else []):
        h = l.get("href", "")
        if not h.startswith("/"):
            continue
        fp = os.path.join(REPO, h.strip("/").replace("/", os.sep))
        ok = os.path.isfile(fp + ".html") or os.path.isfile(os.path.join(fp, "index.html"))
        if not ok:
            e("相关链接目标不存在: %s" % h)
        if "/products#" in h:
            w("相关链接仍指向旧锚点: %s" % h)

    if verbose:
        for m in errs:
            print("  [错误] %s" % m)
        for m in warns:
            print("  [提醒] %s" % m)
    return errs, warns


# ---------------------------------------------------------------- cmds
def cmd_extract(a):
    d = extract(a.page if os.path.isabs(a.page) else os.path.join(REPO, a.page))
    out = json.dumps(d, ensure_ascii=False, indent=2)
    if a.out:
        if os.path.dirname(a.out) and not os.path.isdir(os.path.dirname(a.out)):
            os.makedirs(os.path.dirname(a.out))
        with io.open(a.out, "w", encoding="utf-8", newline="\n") as f:
            f.write(out + "\n")
        print("已写出: %s" % a.out)
    else:
        print(out)


def cmd_render(a):
    with io.open(a.data, encoding="utf-8") as f:
        d = json.load(f)
    donor = a.donor or DEFAULT_DONOR
    html = render_page(d, os.path.join(REPO, donor))
    dest = a.out or os.path.join(REPO, "products", d["category"], d["slug"] + ".html")
    if a.write:
        write_crlf(dest, html)
        n = len(html.encode("utf-8"))
        print("已写入: %s" % os.path.relpath(dest, REPO))
        print("字节: %d  CRLF: %d  裸LF: %d"
              % (n, html.count("\r\n"), html.count("\n") - html.count("\r\n")))
        errs, _ = check(d, verbose=False)
        print("校验: %s" % ("通过" if not errs else "%d 项错误" % len(errs)))
    else:
        print(html[:600])
        print("...\n[预览模式] 共 %d 字节，加 --write 落盘" % len(html.encode("utf-8")))


def cmd_check(a):
    with io.open(a.data, encoding="utf-8") as f:
        d = json.load(f)
    errs, warns = check(d)
    print("=" * 60)
    print("错误 %d 项 / 提醒 %d 项" % (len(errs), len(warns)))
    print("结果: %s" % ("通过" if not errs else "未通过"))
    return 0 if not errs else 1


CANON_MARKS = ("Product Overview", "<h3>Applications</h3>",
               "<h3>Who is this product for?</h3>", 'class="feature-grid"',
               'class="spec-table"', 'class="faq-grid"', 'class="seo-links"',
               'class="cta-band"', "</strong><p>")


def is_canonical(raw_main):
    f = re.sub(r">\s+<", "><", raw_main)
    if not all(x in f for x in CANON_MARKS):
        return False
    return (len(re.findall(r'class="feature-card"', f)) == 6
            and len(re.findall(r"<details>", f)) == 6
            and len(re.findall(r'class="seo-links"', f)) == 2)



def _main_text(t):
    m = re.search(r"<main\b.*?</main>", t, re.S)
    if not m:
        return ""
    x = re.sub(r"<script.*?</script>|<style.*?</style>", " ", m.group(0), flags=re.S)
    x = re.sub(r"<[^>]+>", " ", x)
    return re.sub(r"\s+", " ", html.unescape(x)).strip()


def _jsonld(t):
    out = {}
    for blk in re.findall(r'<script type="application/ld\+json">(.*?)</script>', t, re.S):
        try:
            o = json.loads(blk)
        except ValueError:
            return None
        out[o.get("@type", "?")] = o
    return out


def _meta(t):
    d = {}
    for k, v in re.findall(r'<meta content="([^"]*)" (?:property|name)="([^"]*)"', t):
        d[v] = k
    return d


def semantic_equal(a, b):
    """内容等价性：正文文本、JSON-LD、meta 全一致，只允许标签顺序/字段顺序不同。"""
    if _main_text(a) != _main_text(b):
        return False, "正文文本不同"
    if _jsonld(a) != _jsonld(b):
        return False, "JSON-LD 内容不同"
    if _meta(a) != _meta(b):
        return False, "meta 内容不同"
    ta = re.search(r"<title>(.*?)</title>", a)
    tb = re.search(r"<title>(.*?)</title>", b)
    if (ta and ta.group(1)) != (tb and tb.group(1)):
        return False, "title 不同"
    return True, "内容等价"


def cmd_roundtrip(a):
    """用供体外壳 + 每页自己抽出的数据，重建该页，与线上文件逐字节比较。"""
    P = os.path.join(REPO, "products")
    donor = os.path.join(REPO, a.donor or DEFAULT_DONOR)
    pages = []
    for c in sorted(os.listdir(P)):
        dp = os.path.join(P, c)
        if not os.path.isfile(os.path.join(dp, "index.html")):
            continue
        for f in sorted(os.listdir(dp)):
            if f.endswith(".html") and f != "index.html":
                pages.append(os.path.join(dp, f))
    ok = fail = skip = skip_schema = equiv = 0
    fails = []
    for p in pages:
        t = read(p)
        raw = _one(r"<main\b.*?</main>", t, "main").group(0)
        if not is_canonical(raw):
            skip += 1
            continue
        if '"@type":"Product"' not in t:
            skip_schema += 1
            continue
        try:
            d = extract(p)
            got = render_page(d, donor)
            if got == t:
                ok += 1
            else:
                eq, why = semantic_equal(t, got)
                if eq:
                    equiv += 1
                else:
                    fail += 1
                    i = next((k for k in range(min(len(got), len(t))) if got[k] != t[k]),
                             min(len(got), len(t)))
                    fails.append((os.path.relpath(p, REPO), len(got), len(t) + 0,
                                  "语义差异: %s" % why,
                                  t[max(0, i - 70):i + 90]))
        except Exception as ex:
            fail += 1
            fails.append((os.path.relpath(p, REPO), 0, 0, "EXC: %s" % ex, ""))
    total = ok + equiv + fail
    print("模板验证集（统一规范页）: 共 %d 页" % total)
    print("  逐字节复现通过: %d" % ok)
    print("  仅标签/字段顺序不同、内容等价: %d" % equiv)
    print("  实质失败: %d" % fail)
    print("历史变体（正文结构不同，不参与验证）: %d 页" % skip)
    print("缺 Product 结构化数据的页: %d 页" % skip_schema)
    for rp, lg, lw, wnt, g in fails[: a.limit]:
        print("-" * 70)
        print("失败: %s  (生成 %d 字节 / 原文件 %d 字节)" % (rp, lg, lw))
        print("  原文件: %s" % wnt.replace("\r\n", "\\n"))
        print("  生成  : %s" % g.replace("\r\n", "\\n"))
    return 0 if fail == 0 else 1



# ---------------------------------------------------------------- register
def _grid_end(text, s):
    depth = 0
    i = s
    while True:
        o = text.find("<div", i)
        c = text.find("</div>", i)
        if c < 0:
            return -1
        if o != -1 and o < c:
            depth += 1
            i = o + 4
        else:
            depth -= 1
            i = c + 6
            if depth == 0:
                return i


def _pick_grid(text, cat):
    """按格子里出现的 /products/<cat>/ 链接数定位所属分类格子。"""
    hits = []
    for m in re.finditer(r'<div class="prod-grid[^"]*"', text):
        e = _grid_end(text, m.start())
        if e < 0:
            continue
        blk = text[m.start():e]
        n = len(re.findall(r'href="/products/%s/' % re.escape(cat), blk))
        if n:
            hits.append((n, m.start(), e))
    if not hits:
        return None, "找不到含该分类链接的 prod-grid"
    hits.sort(reverse=True)
    if len(hits) > 1 and hits[0][0] == hits[1][0]:
        return None, "两个格子链接数相同(%d)，无法确定归属" % hits[0][0]
    return hits[0], None


def _make_card(proto, d, href, specs):
    c = proto
    c = re.sub(r'alt="[^"]*"', 'alt="%s"' % d["hero_img_alt"], c, count=1)
    img = d["hero_src"]
    pm = re.search(r'src="([^"]*)"', proto)
    if pm and not pm.group(1).startswith("/") and img.startswith("/"):
        img = img.lstrip("/")
    c = re.sub(r'src="[^"]*"', 'src="%s"' % img, c, count=1)
    c = re.sub(r"<h3>.*?</h3>", "<h3>%s</h3>" % d["name"], c, count=1, flags=re.S)
    tags = "".join('<span class="tag">%s</span>' % t for t in d["card_tags"])
    c = re.sub(r'<div class="prod-tags">.*?</div>',
               '<div class="prod-tags">%s</div>' % tags, c, count=1, flags=re.S)
    m = re.search(r'<ul class="prod-specs">(.*?)</ul>', c, re.S)
    inner = m.group(1)
    sep = "\r\n" if inner.startswith("\r\n") else ("\n" if inner.startswith("\n") else "")
    tail = "\r\n" if inner.endswith("\r\n") else ("\n" if inner.endswith("\n") else "")
    new_inner = sep + sep.join("<li>%s</li>" % x for x in specs) + tail
    c = c[:m.start(1)] + new_inner + c[m.end(1):]
    c = re.sub(r'(<a class="btn btn-outline btn-sm" href=")[^"]*(">View Details</a>)',
               lambda m2: m2.group(1) + href + m2.group(2), c, count=1)
    c = re.sub(r'(<span class="model">)[^<]*(</span>)',
               lambda m2: m2.group(1) + d["model"] + m2.group(2), c, count=1)
    c = re.sub(r'data-product="[^"]*"', 'data-product="%s"' % d["name"], c)
    return c


def _insert_after_last_card(text, start, end, card):
    seg = text[start:end]
    k = seg.rfind("</article>")
    if k < 0:
        return None
    pos = start + k + len("</article>")
    sep = "\r\n\r\n" if text[pos:pos + 4] == "\r\n\r\n" else "\r\n"
    return text[:pos] + sep + card + text[pos:]



def _best_proto(text, start, end):
    """容器内挑格式最规范（换行最完整）的一张卡片当模板，避免拿到压缩成一行的旧卡。"""
    best, best_n = None, -1
    for m in re.finditer(r'<article class="prod-card', text[start:end]):
        s0 = start + m.start()
        e0 = text.find("</article>", s0)
        if e0 < 0:
            continue
        e0 += len("</article>")
        blk = text[s0:e0]
        n = blk.count("\\r\\n")
        if n > best_n:
            best, best_n = (s0, e0), n
    return best

def cmd_register(a):
    with io.open(a.data, encoding="utf-8") as f:
        d = json.load(f)
    errs, _ = check(d, verbose=False)
    if errs:
        print("数据校验未通过，未做任何改动：")
        for m in errs:
            print("  [错误] %s" % m)
        return 1
    slug, cat = d["slug"], d["category"]
    href = "/products/%s/%s" % (cat, slug)
    page = os.path.join(REPO, "products", cat, slug + ".html")
    if not os.path.isfile(page):
        print("详情页还不存在，请先 render --write：%s" % os.path.relpath(page, REPO))
        return 1
    specs = d.get("card_specs") or list(d["features"])[:5]
    d.setdefault("card_tags", [d.get("card_tag") or d["type_label"]])
    if not d.get("card_tags"):
        d["card_tags"] = [d["type_label"]]

    jobs = []
    cp = os.path.join(REPO, "products", cat, "index.html")
    t = read(cp)
    bp = _best_proto(t, 0, len(t))
    if not bp:
        print("品类页没有可参照的卡片，跳过：%s" % os.path.relpath(cp, REPO))
    else:
        card = _make_card(t[bp[0]:bp[1]], d, href, specs)
        jobs.append((cp, _insert_after_last_card(t, 0, len(t), card)))

    pp = os.path.join(REPO, "products.html")
    t2 = read(pp)
    hit, why = _pick_grid(t2, cat)
    if not hit:
        print("总览页定位失败：%s（这一步跳过）" % why)
    else:
        n, gs, ge = hit
        bp2 = _best_proto(t2, gs, ge)
        if not bp2:
            print("总览页分类格子里没有可参照卡片，跳过")
        else:
            card2 = _make_card(t2[bp2[0]:bp2[1]], d, href, specs)
            jobs.append((pp, _insert_after_last_card(t2, gs, ge, card2)))
            print("总览页归属格子：该分类链接 %d 处" % n)

    smp = os.path.join(REPO, "sitemap.xml")
    t3 = read(smp)
    loc = "%s/products/%s/%s" % (SITE, cat, slug)
    if loc in t3:
        print("sitemap 已存在该 URL，跳过")
    else:
        entry = "<url><loc>%s</loc><lastmod>%s</lastmod></url>" % (loc, a.date)
        i3 = t3.rindex("</urlset>")
        jobs.append((smp, t3[:i3] + entry + "\r\n" + t3[i3:]))

    print("=" * 60)
    for path, newtext in jobs:
        rel = os.path.relpath(path, REPO)
        old = read(path)
        delta = len(newtext.encode("utf-8")) - len(old.encode("utf-8"))
        print("%-42s %+d 字节   CRLF %d -> %d"
              % (rel, delta, old.count("\r\n"), newtext.count("\r\n")))
    if a.write:
        for path, newtext in jobs:
            write_crlf(path, newtext)
        print("\n已写入 %d 个文件。" % len(jobs))
    else:
        print("\n[预览] 未写入。确认无误后加 --write")
    return 0


def main():
    ap = argparse.ArgumentParser(description="ICEN 产品详情页生成器")
    sub = ap.add_subparsers(dest="cmd", required=True)

    x = sub.add_parser("extract", help="现有页面 -> 数据模板")
    x.add_argument("page")
    x.add_argument("-o", "--out")
    x.set_defaults(func=cmd_extract)

    r = sub.add_parser("render", help="数据 -> 页面")
    r.add_argument("data")
    r.add_argument("--donor", help="外壳供体页")
    r.add_argument("-o", "--out")
    r.add_argument("--write", action="store_true")
    r.set_defaults(func=cmd_render)

    c = sub.add_parser("check", help="校验数据")
    c.add_argument("data")
    c.set_defaults(func=cmd_check)

    t = sub.add_parser("roundtrip", help="回归自检：零差异复现全部现有页")
    t.add_argument("--donor", help="外壳供体页")
    t.add_argument("--limit", type=int, default=5)
    t.set_defaults(func=cmd_roundtrip)

    g = sub.add_parser("register", help="把产品登记到品类页/总览页/sitemap")
    g.add_argument("data")
    g.add_argument("--date", default=None, help="sitemap lastmod，默认今天")
    g.add_argument("--write", action="store_true")
    g.set_defaults(func=cmd_register)

    a = ap.parse_args()
    if getattr(a, "func", None) is cmd_register and not a.date:
        import datetime
        a.date = datetime.date.today().isoformat()
    sys.exit(a.func(a) or 0)


if __name__ == "__main__":
    main()
