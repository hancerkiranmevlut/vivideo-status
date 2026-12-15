#!/usr/bin/env python3
"""Translate custom-site/i18n/en.json into the 29 other locales with GPT (the privacy center's script, adapted).

    python3 scripts/translate.py                 # translate what is new or changed in English
    python3 scripts/translate.py --force         # translate everything again
    python3 scripts/translate.py --only de,tr    # some locales only
    python3 scripts/build-locales.py             # then rebuild the pages

English is the source of truth. A key is (re)translated when a locale does not have it, or when its
English text differs from the snapshot taken at the last full run (scripts/.en-snapshot.json).

The footer's link names (Help Center, Trust Center, Privacy, ...) and the "Language" label are copied from
the help center's translations (../vivideo-help/messages/<locale>.json) when that repo sits next to this
one and its English matches ours, so every Vivideo site names its siblings the same way. Without it they
are translated like the rest.

API key: OPENAI_API_KEY from the environment, else the key the landing page's translation scripts use
(../vivideo-landing-page/scripts/translate-all-languages.py). It is read at run time and never stored here.
Standard library only.
"""
import argparse, json, os, re, sys, urllib.request, random, time, urllib.error
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
I18N = ROOT / "custom-site" / "i18n"
SNAPSHOT = ROOT / "scripts" / ".en-snapshot.json"
LANDING_KEY_FILE = ROOT.parent / "vivideo-landing-page" / "scripts" / "translate-all-languages.py"
HELP_MESSAGES = ROOT.parent / "vivideo-help" / "messages"

# The same 29 languages as the other Vivideo sites (scripts/build-locales.py LOCALES without English).
LANG = {"ar":"Arabic","bg":"Bulgarian","cs":"Czech","da":"Danish","de":"German","el":"Greek","es":"Spanish",
        "fi":"Finnish","fr":"French","he":"Hebrew","hi":"Hindi","hu":"Hungarian","id":"Indonesian","it":"Italian",
        "ja":"Japanese","ko":"Korean","lt":"Lithuanian","nl":"Dutch","no":"Norwegian (Bokmål)","pl":"Polish",
        "pt-br":"Brazilian Portuguese","ro":"Romanian","ru":"Russian","sv":"Swedish","th":"Thai","tr":"Turkish",
        "uk":"Ukrainian","vi":"Vietnamese","zh-hans":"Simplified Chinese"}

# Keys whose text is the help center's (same key path there).
SHARED = ["nav.language", "footer.rights", "footer.operatedBy", "footer.familyTitle", "footer.vivideo", "footer.help",
          "footer.trust", "footer.privacySite", "footer.brand", "footer.community", "footer.status", "footer.developers",
          "footer.legalTitle", "footer.terms", "footer.privacy", "footer.contact"]

SYS = """You translate the text of a company's service status page from English to {lang}. The company is
Vivideo, an AI video platform. The page shows whether each Vivideo service is up, its uptime and response
time, and the days with downtime, like the status pages of other software companies.

You receive a JSON object that maps keys to English strings. The keys tell you where a string appears
(nav = header, hero = top of the page, facts = a small summary box, services = the per-service uptime bars,
js.status = one-word status labels, js.banner = the overall status message, footer = page footer,
*Subject = the subject line of an email to support). Return a JSON object with exactly the same keys,
each value translated to {lang}.

Rules:
- Translate the meaning accurately. Never add, drop, strengthen or weaken a statement; numbers such as
  "5 minutes", "60 minutes", "once a day" stay the same.
- Use the clear, calm, precise register that software status pages use in {lang}. Natural {lang}, not word for word.
  Address the reader formally wherever {lang} distinguishes formal and informal "you" (for example German Sie,
  French vous, Spanish usted, Turkish siz, Dutch u, Russian/Ukrainian Вы, Polish Pan/Pani or impersonal forms),
  as the Vivideo Trust Center does.
- Use the standard {lang} terms for status-page words: Operational, Degraded, Downtime, Uptime, Response time,
  Incident. Status labels (js.status.*) are short adjectives or nouns shown in a small chip.
- Placeholders in braces, such as {service}, {duration}, {value}, {up}, {total}, {time}, {days}, {range},
  {counts}, {status} and {count}, stay exactly as written (never translate the word inside the braces), and
  every placeholder of the English string appears exactly once in the translation. Put them where {lang}
  grammar needs them. {duration} is already a full phrase such as "45 minutes"; {value} is a number with its
  unit such as "99.9%" or "120 ms"; {range} is a date range; {days} is e.g. "90 days".
- The inline mark <b>...</b> stays exactly as written, around the translated word(s) that hold the number.
- Keep these exactly as written, in Latin script: Vivideo, Vazo, Inc., vivideo.ai, status.vivideo.ai,
  support@vivideo.ai, and the postal address "651 N Broad St, Suite 201, Middletown, DE 19709, United States".
  "Vivideo Status" is the page's name: write it as the natural {lang} equivalent of "Vivideo status page"
  keeping the word Vivideo.
- Keep the text about as long as the English. Short labels (buttons, menu items, chips) must stay short.
- Return only the JSON object."""


def api_key():
    key = os.getenv("OPENAI_API_KEY")
    if key:
        return key
    if LANDING_KEY_FILE.exists():
        m = re.search(r'OPENAI_API_KEY\s*=\s*"(sk-[^"]+)"', LANDING_KEY_FILE.read_text())
        if m:
            return m.group(1)
    sys.exit("No OpenAI key: set OPENAI_API_KEY, or keep vivideo-landing-page next to this repo.")


def flatten(obj, prefix=""):
    out = {}
    for k, v in obj.items():
        path = f"{prefix}.{k}" if prefix else k
        if isinstance(v, dict):
            out.update(flatten(v, path))
        else:
            out[path] = v
    return out


def unflatten_like(template, flat, prefix=""):
    """Rebuild a nested object in the key order of `template` (English), from flat path -> value."""
    out = {}
    for k, v in template.items():
        path = f"{prefix}.{k}" if prefix else k
        if isinstance(v, dict):
            out[k] = unflatten_like(v, flat, path)
        elif path in flat:
            out[k] = flat[path]
    return out


MARK = re.compile(r"</?[a-z][a-z0-9-]*>|\{\w+\}")


def marks_ok(en, tr):
    """The translation keeps every inline mark and placeholder of the English text."""
    return sorted(MARK.findall(en)) == sorted(MARK.findall(tr))


def shared_strings(loc, en):
    """The help center's text for the SHARED keys, where its English is the same as ours."""
    try:
        help_en = flatten(json.loads((HELP_MESSAGES / "en.json").read_text()))
        help_loc = flatten(json.loads((HELP_MESSAGES / f"{loc}.json").read_text()))
    except (OSError, ValueError):
        return {}
    return {k: help_loc[k] for k in SHARED
            if k in en and help_en.get(k) == en[k] and isinstance(help_loc.get(k), str) and help_loc[k].strip()
            and marks_ok(en[k], help_loc[k])}


def call(strings, lang, model, key):
    body = {"model": model, "messages": [
        {"role": "system", "content": SYS.replace("{lang}", lang)},
        {"role": "user", "content": json.dumps(strings, ensure_ascii=False)}],
        "response_format": {"type": "json_object"}}
    if model.startswith(("gpt-5", "gpt-6")) or re.match(r"^o\d", model):
        body["reasoning_effort"] = "low"
    else:
        body["temperature"] = 0.2
    req = urllib.request.Request("https://api.openai.com/v1/chat/completions", data=json.dumps(body).encode(),
                                 headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"})
    last = None
    for attempt in range(10):
        try:
            with urllib.request.urlopen(req, timeout=300) as r:
                got = json.loads(json.loads(r.read())["choices"][0]["message"]["content"])
            bad = [k for k in strings if not isinstance(got.get(k), str) or not got[k].strip() or not marks_ok(strings[k], got[k])]
            if bad:
                last = f"{len(bad)} keys missing or with broken marks ({', '.join(bad[:3])})"
                continue
            return {k: got[k] for k in strings}
        except urllib.error.HTTPError as e:  # rate limit / server error: wait and try again
            last = f"HTTP {e.code}: {e.read()[:300]!r}"
            if e.code not in (408, 409, 429, 500, 502, 503, 504):
                break
            wait = float(e.headers.get("retry-after") or 0) or min(60, 2 ** attempt)
            time.sleep(wait + random.random())
            continue
        except Exception as e:  # network / bad JSON: try again
            last = str(e)
            time.sleep(min(30, 2 ** attempt) + random.random())
    print(f"    {lang}: failed ({last})", flush=True)
    return None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--force", action="store_true", help="translate every key again")
    ap.add_argument("--only", default="", help="comma-separated locales")
    ap.add_argument("--model", default="gpt-6.2-sol")
    ap.add_argument("--workers", type=int, default=int(os.getenv("TRANSLATE_WORKERS", "64")), help="parallel requests")
    a = ap.parse_args()

    en_nested = json.loads((I18N / "en.json").read_text())
    en = flatten(en_nested)
    snap = json.loads(SNAPSHOT.read_text()) if SNAPSHOT.exists() else {}
    changed = {k for k, v in en.items() if snap.get(k) != v}
    targets = [l for l in (a.only.split(",") if a.only else LANG) if l in LANG]
    key = api_key()

    def do(loc):
        path = I18N / f"{loc}.json"
        have = flatten(json.loads(path.read_text())) if path.exists() else {}
        shared = shared_strings(loc, en)
        todo = {k: v for k, v in en.items() if k not in shared and (a.force or k not in have or k in changed)}
        if todo:
            got = call(todo, LANG[loc], a.model, key)
            if got is None:
                return loc, None, 0
            have.update(got)
        have.update(shared)
        have = {k: v for k, v in have.items() if k in en}  # drop keys English no longer has
        path.write_text(json.dumps(unflatten_like(en_nested, have), ensure_ascii=False, indent=2) + "\n")
        return loc, len(todo), len(shared)

    failed = []
    with ThreadPoolExecutor(max_workers=a.workers) as ex:
        for f in as_completed([ex.submit(do, loc) for loc in targets]):
            loc, n, s = f.result()
            if n is None:
                failed.append(loc)
            else:
                print(f"  {loc}: {n} strings translated, {s} from the help center", flush=True)

    if failed:
        sys.exit(f"FAILED: {', '.join(sorted(failed))} (snapshot not updated; run again)")
    if not a.only:
        SNAPSHOT.write_text(json.dumps(en, ensure_ascii=False, indent=2) + "\n")
    print(f"done: {len(targets)} locales, {len(en)} strings each")
    print("Next: python3 scripts/build-locales.py")


if __name__ == "__main__":
    main()
