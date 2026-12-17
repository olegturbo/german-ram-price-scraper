ALT_BASE = "https://www.alternate.de/Arbeitsspeicher"


def alternate_listing(links, pages=(1, 2)):
    cards = "".join(f'<a class="card" href="{u}">x</a>' for u in links)
    nav = "".join(f'<a class="btn m-1 btn-outline-gray-light" href="#">{p}</a>' for p in pages)
    return (
        f'<div class="d-flex justify-content-center align-items-baseline">{nav}'
        f'<a class="btn m-1" href="#">›</a></div>'
        f'<div class="grid-container">{cards}</div>'
    )


def alternate_product(name="Kingston DIMM 16 GB DDR5-6000", price="€ 94,90", ean="4711"):
    return f"""
    <strong class="product-name">{name}</strong>
    <span class="price">{price}</span>
    <div class="d-block details-www mb-2"><table>
      <tr><td class="c1">Typ</td><td class="c4">DDR5</td></tr>
      <tr><td class="c1">EAN</td><td class="c4">{ean}</td></tr>
      <tr><td class="c1"></td><td class="c4">ignorat</td></tr>
      <tr><td class="c1">Kapazität</td><td class="c4">16 GB</td></tr>
    </table></div>
    """


CK_ROOT = "https://www.caseking.de/"


def caseking_listing(hrefs, last=3):
    items = "".join(f'<a class="link" href="{h}">x</a>' for h in hrefs)
    pages = "".join(f'<li><a class="page-link">{i}</a></li>' for i in range(1, last + 1))
    return (
        f'<div class="product-grid">{items}</div>'
        f'<ul class="pagination">{pages}<li><a class="page-link">Next</a></li></ul>'
    )


def caseking_product(new_markup=True, ean="0649528937780"):
    key = '<th class="fw-normal" scope="row"><div class="small">{}</div></th>' if new_markup else "<td>{}</td>"
    return f"""
    <h1 class="product-name">Crucial Pro DDR4-3200 32 GB</h1>
    <span class="js-unit-price">1.260,42 €</span>
    <span class="product-attributes-value">MECC-433</span>
    <span class="product-attributes-value">{ean}</span>
    <table class="table">
      <tr><td colspan="2"><div>Colour</div></td></tr>
      <tr>{key.format("Primary Colour")}<td><div class="small">Black</div></td></tr>
      <tr>{key.format("Memory Type")}<td><div class="small">DDR4</div></td></tr>
    </table>
    <table class="table"><tr><td>Compliance</td><td>doc</td></tr></table>
    """


def mindfactory_listing(links):
    return "".join(f'<a class="phover-complete-link" href="{u}">x</a>' for u in links)


def mindfactory_product(name="8GB TeamGroup DDR3-1600", price="nur 29,01*"):
    return f"""
    <h1 class="hidden-xs hidden-sm">{name}</h1>
    <div class="pprice">{price}</div>
    <table class="table">
      <tr><td>EAN:</td><td>765441</td></tr>
      <tr><td>Bauform:</td><td>DIMM</td></tr>
      <tr><td>doar o celulă</td></tr>
    </table>
    """


def ld_json(price="1179.90", gtin="4711658482259", availability="https://schema.org/InStock", wrap=list):
    import json

    product = {
        "@context": "https://schema.org/",
        "@type": "Product",
        "name": "RAM",
        "gtin": gtin,
        "offers": {"@type": "Offer", "price": price, "priceCurrency": "EUR", "availability": availability},
    }
    data = wrap([{"@type": "BreadcrumbList"}, product]) if wrap else product
    return f'<script type="application/ld+json">{json.dumps(data)}</script>'


def caseking_discounted(with_ld=True):
    """Markup real Caseking la reducere: prețul vechi în <del>, cel actual în .js-sales."""
    return f"""
    <h1 class="product-name">V-Color Manta 64 GB</h1>
    <div class="price js-price"><span>
      <span class="sales-original"><del><span class="strike-through list">
        <span class="value" content="1299.90"><span class="js-unit-price">1.299,90 €</span></span>
      </span></del></span>
      <span class="sales js-sales"><span class="value" content="1179.90">
        <span class="js-unit-price">1.179,90 €</span></span></span>
    </span></div>
    <div id="specification"><table class="table">
      <tr><td colspan="2">Dimensions</td></tr>
      <tr><th>Height</th><td>43 mm</td></tr>
      <tr><td colspan="2">Memory</td></tr>
      <tr><th>Height</th><td>44 mm</td></tr>
      <tr><th>Memory Type</th><td>DDR5</td></tr>
    </table></div>
    {ld_json() if with_ld else ""}
    """


def alternate_product_grouped():
    """Tabel Alternate cu sub-rânduri (c2): Timings are 4 valori, Speicherchips are propria «Anzahl»."""
    return """
    <strong class="product-name">Kingston FURY 64 GB DDR5-6000</strong>
    <span class="price">€ 1.456,00</span>
    <div class="d-block details-www mb-2"><table>
      <tr><td class="c1">EAN</td><td class="c4">0740617342819</td></tr>
      <tr><td class="c1">Anzahl</td><td class="c4">2 Stück</td></tr>
      <tr><td class="c1">Beleuchtung</td><td class="c2">Farbe</td><td class="c4">RGB</td></tr>
      <tr><td class="c1">Speicherchips</td><td class="c2">Anzahl</td><td class="c4">32 (16 pro Modul)</td></tr>
      <tr><td class="c1">Timings</td><td class="c2">CAS Latency (CL)</td><td class="c4">30</td></tr>
      <tr><td class="c1"></td><td class="c2">RAS-to-CAS-Delay (tRCD)</td><td class="c4">36</td></tr>
      <tr><td class="c1"></td><td class="c2">RAS-Precharge-Time (tRP)</td><td class="c4">36</td></tr>
    </table></div>
    """
