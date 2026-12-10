import io,re
h=io.open(r"C:\Users\13546\AccioWork\2026-09-02-13-54-22-916-63014bc7\icen-b2b-site\index.html",encoding="utf-8").read()
cards=re.findall(r'<article class="prod-card[^"]*".*?</article>',h,re.S)
print("卡片数:", len(cards))
for c in cards:
    h3=re.search(r"<h3[^>]*>(.*?)</h3>",c,re.S)
    nm=re.sub(r"<[^>]+>","",h3.group(1)).strip() if h3 else "?"
    links=[x for x in re.findall(r'href="([^"]+)"',c) if "/products/" in x]
    print("  %-56s 详情链接=%d %s" % (nm[:56], len(links), links[:1]))
