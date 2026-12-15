#!/usr/bin/env python3
"""Build the status page in 30 languages from one template. Python 3 standard library only.

    python3 scripts/build-locales.py            # write the pages, sitemap.xml and the llms.txt language list
    python3 scripts/build-locales.py --check    # only check the translations, write nothing (exit 1 on a problem)
    python3 scripts/build-locales.py --strict   # also fail when a locale lacks a key (default: English is used)

Input:  site-src/index.template.html and custom-site/i18n/<locale>.json (English, en.json, is the source).
Output: custom-site/index.html (English, at the root), custom-site/<locale>/index.html for the 29 others,
        custom-site/sitemap.xml, and the "## Languages" section of custom-site/llms.txt.

The output is committed: GitHub Pages publishes custom-site/ as it is, there is no build step in CI.
So after changing the template or a translation, run this script and commit what it wrote.

Template tokens:
  {{t:path.to.key}}    the translated string, HTML-escaped (safe in text and in attributes)
  {{url:path.to.key}}  the translated string, percent-encoded (for mailto subjects)
  {{lang}} {{dir}} {{base}} {{canonical}} {{alternates}} {{ogLocale}} {{ogAlternates}} {{mainSite}}
  {{localeName}} {{langMenu}} {{year}} {{intlLocale}} {{jsStrings}} {{generated}}
"""
import argparse
import datetime
import html
import json
import re
import sys
import urllib.parse
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SITE = ROOT / "custom-site"
I18N = SITE / "i18n"
TEMPLATE = ROOT / "site-src" / "index.template.html"
SITE_URL = "https://status.vivideo.ai"
MAIN_SITE_URL = "https://vivideo.ai"  # vivideo.ai has the same 30 locales under /<locale>

# The 30 locales of the other Vivideo sites, in their order, with their native names
# (vivideo-help/locales.json "available"). English first, at the root.
LOCALES = [
    ("en", "English"), ("ar", "العربية"), ("bg", "Български"), ("zh-hans", "汉语"), ("cs", "Čeština"),
    ("da", "Dansk"), ("nl", "Nederlands"), ("fi", "Suomi"), ("fr", "Français"), ("de", "Deutsch"),
    ("el", "Ελληνικά"), ("he", "עברית"), ("hi", "हिन्दी"), ("hu", "Magyar"), ("id", "Bahasa Indonesia"),
    ("it", "Italiano"), ("ja", "日本語"), ("ko", "한국어"), ("lt", "Lietuvių"), ("no", "Norsk"),
    ("pl", "Polski"), ("pt-br", "Português"), ("ro", "Română"), ("ru", "Русский"), ("es", "Español"),
    ("sv", "Svenska"), ("th", "ไทย"), ("tr", "Türkçe"), ("uk", "Українська"), ("vi", "Tiếng Việt"),
]
RTL = {"ar", "he"}
HREFLANG = {"pt-br": "pt-BR", "zh-hans": "zh-Hans"}  # also the <html lang>
INTL = {"pt-br": "pt-BR", "zh-hans": "zh-Hans", "no": "nb"}  # the locale given to Intl in the browser
OG_LOCALES = {
    "en": "en_US", "ar": "ar_AR", "bg": "bg_BG", "cs": "cs_CZ", "da": "da_DK", "de": "de_DE", "el": "el_GR", "es": "es_ES",
    "fi": "fi_FI", "fr": "fr_FR", "he": "he_IL", "hi": "hi_IN", "hu": "hu_HU", "id": "id_ID", "it": "it_IT", "ja": "ja_JP",
    "ko": "ko_KR", "lt": "lt_LT", "nl": "nl_NL", "no": "nb_NO", "pl": "pl_PL", "pt-br": "pt_BR", "ro": "ro_RO", "ru": "ru_RU",
    "sv": "sv_SE", "th": "th_TH", "tr": "tr_TR", "uk": "uk_UA", "vi": "vi_VN", "zh-hans": "zh_CN",
}

MARK = re.compile(r"</?[a-z][a-z0-9-]*>|\{\w+\}")  # inline marks and {placeholders}: must match English
TOKEN = re.compile(r"\{\{([a-zA-Z]+)(?::([\w.]+))?\}\}")


def hreflang(loc):
    return HREFLANG.get(loc, loc)


def page_url(loc):
    return f"{SITE_URL}/" if loc == "en" else f"{SITE_URL}/{loc}/"


def flatten(obj, prefix=""):
    out = {}
    for k, v in obj.items():
        path = f"{prefix}.{k}" if prefix else k
        if isinstance(v, dict):
            out.update(flatten(v, path))
        else:
            out[path] = v
    return out


def unflatten(flat):
    out = {}
    for path, v in flat.items():
        node = out
        *parents, last = path.split(".")
        for p in parents:
            node = node.setdefault(p, {})
        node[last] = v
    return out


def load_strings(strict):
    """Every locale's flat strings, English filling any gap. Returns (strings, problems, warnings)."""
    en = flatten(json.loads((I18N / "en.json").read_text(encoding="utf-8")))
    strings, problems, warnings = {"en": en}, [], []
    for loc, _ in LOCALES[1:]:
        path = I18N / f"{loc}.json"
        have = flatten(json.loads(path.read_text(encoding="utf-8"))) if path.exists() else {}
        missing = [k for k in en if not isinstance(have.get(k), str) or not have[k].strip()]
        extra = [k for k in have if k not in en]
        broken = [k for k in en if k in have and isinstance(have[k], str) and sorted(MARK.findall(en[k])) != sorted(MARK.findall(have[k]))]
        if missing:
            (problems if strict else warnings).append(f"{loc}: {len(missing)} keys missing, English used ({', '.join(missing[:5])}{'…' if len(missing) > 5 else ''})")
        if extra:
            warnings.append(f"{loc}: {len(extra)} keys English no longer has ({', '.join(extra[:5])})")
        for k in broken:
            problems.append(f"{loc}: {k}: placeholders/marks differ from English: {have[k]!r}")
        strings[loc] = {k: (have[k] if k not in missing and k not in broken else en[k]) for k in en}
    return strings, problems, warnings


def render(template, loc, t):
    base = "" if loc == "en" else "../"
    name = dict(LOCALES)[loc]
    alternates = "\n".join(
        f'  <link rel="alternate" hreflang="{hreflang(l)}" href="{page_url(l)}">' for l, _ in LOCALES
    ) + f'\n  <link rel="alternate" hreflang="x-default" href="{page_url("en")}">'
    og_alternates = "\n".join(
        f'  <meta property="og:locale:alternate" content="{OG_LOCALES[l]}">' for l, _ in LOCALES if l != loc
    )
    menu = "\n".join(
        '            <a href="{href}" hreflang="{hl}" lang="{hl}"{cur}>{name}</a>'.format(
            href=(base + ("" if l == "en" else f"{l}/")) or "./",
            hl=hreflang(l),
            cur=' aria-current="true"' if l == loc else "",
            name=html.escape(n),
        )
        for l, n in LOCALES
    )
    js = {k[3:]: v for k, v in t.items() if k.startswith("js.")}
    values = {
        "generated": f"Generated by scripts/build-locales.py from site-src/index.template.html and custom-site/i18n/{loc}.json. Do not edit by hand.",
        "lang": hreflang(loc),
        "dir": "rtl" if loc in RTL else "ltr",
        "base": base,
        "canonical": page_url(loc),
        "alternates": alternates,
        "ogLocale": OG_LOCALES[loc],
        "ogAlternates": og_alternates,
        "mainSite": MAIN_SITE_URL if loc == "en" else f"{MAIN_SITE_URL}/{loc}",
        "localeName": html.escape(name),
        "langMenu": menu,
        "year": str(datetime.date.today().year),
        "intlLocale": INTL.get(loc, loc),
        # JSON inside <script>: "</" would end the script element early
        "jsStrings": json.dumps(unflatten(js), ensure_ascii=False).replace("</", "<\\/"),
    }

    def sub(m):
        kind, key = m.group(1), m.group(2)
        if kind == "t":
            if key not in t:
                raise KeyError(f"template uses {{{{t:{key}}}}}, which en.json does not have")
            return html.escape(t[key], quote=True)
        if kind == "url":
            if key not in t:
                raise KeyError(f"template uses {{{{url:{key}}}}}, which en.json does not have")
            return urllib.parse.quote(t[key], safe="")
        if kind in values and key is None:
            return values[kind]
        raise KeyError(f"unknown template token {m.group(0)}")

    out = TOKEN.sub(sub, template)
    left = re.findall(r"\{\{[^}]*\}\}", out)
    if left:
        raise ValueError(f"{loc}: unresolved tokens {left[:3]}")
    return out


def sitemap():
    xml = ['<?xml version="1.0" encoding="UTF-8"?>',
           '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9" xmlns:xhtml="http://www.w3.org/1999/xhtml">']
    links = [f'    <xhtml:link rel="alternate" hreflang="{hreflang(l)}" href="{page_url(l)}"/>' for l, _ in LOCALES]
    links.append(f'    <xhtml:link rel="alternate" hreflang="x-default" href="{page_url("en")}"/>')
    for loc, _ in LOCALES:
        xml += ["  <url>", f"    <loc>{page_url(loc)}</loc>", *links, "    <changefreq>daily</changefreq>", "  </url>"]
    xml.append("</urlset>")
    return "\n".join(xml) + "\n"


def llms_languages(text):
    """Replace (or add, before "## Related") the "## Languages" section of llms.txt."""
    section = (
        "## Languages\n\n"
        "The page is the same in 30 languages; only the words differ. The data (summary.json) is the same for all.\n"
        "English is at the root, every other language under its own folder.\n\n"
        + "\n".join(f"- {name} ({hreflang(loc)}): {page_url(loc)}" for loc, name in LOCALES)
        + "\n\n"
    )
    m = re.search(r"^## Languages\n.*?(?=^## |\Z)", text, flags=re.S | re.M)
    if m:
        return text[:m.start()] + section + text[m.end():]
    i = text.find("## Related")
    return text[:i] + section + text[i:] if i >= 0 else text.rstrip("\n") + "\n\n" + section.rstrip("\n") + "\n"


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--check", action="store_true", help="check the translations only, write nothing")
    ap.add_argument("--strict", action="store_true", help="a missing key is an error, not a warning")
    a = ap.parse_args()

    strings, problems, warnings = load_strings(a.strict)
    for w in warnings:
        print(f"warning: {w}")
    if problems:
        for p in problems:
            print(f"error: {p}")
        sys.exit(f"{len(problems)} problems: nothing written. Fix the JSON (or run scripts/translate.py) and run again.")

    template = TEMPLATE.read_text(encoding="utf-8")
    pages = {loc: render(template, loc, strings[loc]) for loc, _ in LOCALES}
    if a.check:
        print(f"ok: {len(LOCALES)} locales, {len(strings['en'])} strings each")
        return

    for loc, page in pages.items():
        out = SITE / "index.html" if loc == "en" else SITE / loc / "index.html"
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(page, encoding="utf-8")
    (SITE / "sitemap.xml").write_text(sitemap(), encoding="utf-8")
    llms = SITE / "llms.txt"
    llms.write_text(llms_languages(llms.read_text(encoding="utf-8")), encoding="utf-8")
    print(f"wrote {len(pages)} pages (custom-site/index.html + {len(pages) - 1} under custom-site/<locale>/), sitemap.xml, llms.txt")


if __name__ == "__main__":
    main()
