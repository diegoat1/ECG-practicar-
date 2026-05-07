#!/usr/bin/env python3
"""
ECG Practicar - Scraper for ecgmadesimple.ca
Extracts all practice ECG cases (levels 1-5 + electrophysiology) into cases.json.
"""

import json
import re
import sys
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

import requests
from bs4 import BeautifulSoup

BASE_URL = "https://ecgmadesimple.ca"
LEVELS = ["level1", "level2", "level3", "level4", "level5", "electrophysiology"]
OUTPUT_FILE = Path(__file__).parent / "cases.json"
HEADERS = {
    "User-Agent": "Mozilla/5.0 (ECG-Practicar educational scraper)",
}

# Keywords for tagging diagnoses into clinical categories
# (used to pick plausible distractors in the quiz)
CATEGORY_RULES = [
    ("ventricular_rhythm", [
        r"\bventricular\s+tachycardia\b", r"\bventricular\s+fibrillation\b",
        r"\bVT\b", r"\bVF\b", r"\bidioventricular\b", r"\bventricular\s+escape\b",
        r"\btorsades\b", r"\bpolymorphic\s+VT\b",
    ]),
    ("ventricular_ectopy", [
        r"\bpremature\s+ventricular\b", r"\bPVC\b", r"\bventricular\s+ectop",
        r"\bventricular\s+bigeminy\b", r"\bventricular\s+trigeminy\b",
        r"\bventricular\s+couplet\b", r"\bventricular\s+pair\b",
    ]),
    ("svt_fibflutter", [
        r"\batrial\s+fibrillation\b", r"\bAF\b(?![a-z])", r"\bAFib\b",
        r"\batrial\s+flutter\b", r"\bAFL\b", r"\bflutter\b",
    ]),
    ("svt_reentrant", [
        r"\bAVNRT\b", r"\bAV\s+nodal\s+reentr", r"\bAVRT\b",
        r"\bAV\s+reentr", r"\bsupraventricular\s+tachycardia\b", r"\bSVT\b",
        r"\borthodromic\b", r"\bantidromic\b",
    ]),
    ("atrial_tachy", [
        r"\batrial\s+tachycardia\b", r"\bmultifocal\s+atrial\b", r"\bMAT\b",
        r"\bectopic\s+atrial\b",
    ]),
    ("atrial_ectopy", [
        r"\bpremature\s+atrial\b", r"\bPAC\b", r"\batrial\s+ectop",
        r"\batrial\s+bigeminy\b", r"\batrial\s+couplet\b",
    ]),
    ("junctional", [
        r"\bjunctional\s+rhythm\b", r"\bjunctional\s+tachycardia\b",
        r"\bjunctional\s+escape\b", r"\bAV\s+junctional\b",
        r"\bpremature\s+junctional\b",
    ]),
    ("av_block", [
        r"\bAV\s+block\b", r"\bheart\s+block\b", r"\bcomplete\s+block\b",
        r"\bMobitz\b", r"\bWenckebach\b", r"\b1st\s+degree\b", r"\bfirst\s+degree\b",
        r"\b2nd\s+degree\b", r"\bsecond\s+degree\b", r"\b3rd\s+degree\b",
        r"\bthird\s+degree\b", r"\bcomplete\s+heart\s+block\b", r"\bCHB\b",
        r"\bpacemaker\b",
    ]),
    ("bundle_block", [
        r"\bright\s+bundle\s+branch\b", r"\bRBBB\b",
        r"\bleft\s+bundle\s+branch\b", r"\bLBBB\b",
        r"\bfascicular\s+block\b", r"\bLAFB\b", r"\bLPFB\b",
        r"\bhemiblock\b", r"\banterior\s+hemiblock\b", r"\bposterior\s+hemiblock\b",
        r"\bintraventricular\s+conduction\b", r"\bIVCD\b",
        r"\bnonspecific\s+conduction\b", r"\bnon-specific\s+conduction\b",
    ]),
    ("ischemia_mi", [
        r"\bmyocardial\s+infarction\b", r"\b\s*MI\b", r"\bSTEMI\b", r"\bNSTEMI\b",
        r"\bischemi[ac]\b", r"\binfarct", r"\bST\s+elevation\b",
        r"\bST\s+depression\b", r"\bQ\s+waves?\b", r"\bcoronary\b",
    ]),
    ("hypertrophy", [
        r"\bleft\s+ventricular\s+hypertrophy\b", r"\bLVH\b",
        r"\bright\s+ventricular\s+hypertrophy\b", r"\bRVH\b",
        r"\batrial\s+enlargement\b", r"\bLAE\b", r"\bRAE\b",
        r"\bbiatrial\b", r"\bchamber\s+enlargement\b",
    ]),
    ("pericarditis", [
        r"\bpericarditis\b", r"\bpericardial\b",
    ]),
    ("preexcitation", [
        r"\bpreexcitation\b", r"\bpre-excitation\b", r"\bWPW\b",
        r"\bWolff-Parkinson\b", r"\bdelta\s+wave\b",
    ]),
    ("sinus_brady", [
        r"\bsinus\s+bradycardia\b", r"\bsinus\s+pause\b", r"\bsinus\s+arrest\b",
        r"\bsick\s+sinus\b", r"\bSA\s+block\b",
    ]),
    ("sinus_tachy", [
        r"\bsinus\s+tachycardia\b",
    ]),
    ("sinus_normal", [
        r"\bsinus\s+arrhythmia\b", r"\bsinus\s+rhythm\b", r"\bnormal\s+ECG\b",
        r"\bnormal\s+sinus\b", r"\bearly\s+repolarization\b",
    ]),
    ("lead_error", [
        r"\blead\s+error\b", r"\blead\s+misplacement\b", r"\blead\s+reversal\b",
        r"\bmisplaced\s+lead\b", r"\belectrode\s+reversal\b",
    ]),
    ("electrolyte", [
        r"\bhyperkalemia\b", r"\bhypokalemia\b", r"\bhypercalcemia\b",
        r"\bhypocalcemia\b", r"\bhypothermia\b", r"\bdigoxin\b",
        r"\blong\s+QT\b", r"\bshort\s+QT\b", r"\bBrugada\b",
    ]),
]


def get_session():
    s = requests.Session()
    s.headers.update(HEADERS)
    return s


def fetch(session, url, retries=3):
    for attempt in range(retries):
        try:
            r = session.get(url, timeout=20)
            if r.status_code == 200:
                return r.text
            if r.status_code == 404:
                return None
        except requests.RequestException as e:
            if attempt == retries - 1:
                print(f"  FAIL {url}: {e}", file=sys.stderr)
                return None
            time.sleep(1 + attempt)
    return None


def collect_case_urls(session, level_slug):
    """Collect all case URLs from a level index page."""
    url = f"{BASE_URL}/{level_slug}/"
    html = fetch(session, url)
    if not html:
        return []
    soup = BeautifulSoup(html, "html.parser")
    urls = set()
    for a in soup.find_all("a", href=True):
        href = a["href"]
        if not href.startswith("http"):
            continue
        if "ecgmadesimple.ca" not in href:
            continue
        # Match level-case pattern: /1-8/, /2-54/, /3-125/, etc.
        # Also match slug-style: /46-year-old-man-in-the-cardiac-clinic-01446/
        if re.search(r"ecgmadesimple\.ca/\d+-\d+/?$", href):
            # Ensure this is a case, not a tutorial (tutorials are /t1/, /t2/, etc.)
            urls.add(href.rstrip("/") + "/")
        elif re.search(r"ecgmadesimple\.ca/[a-z0-9-]+-\d{4,5}/?$", href):
            # slug-form case URLs (e.g., ...-00306/)
            urls.add(href.rstrip("/") + "/")
    return sorted(urls)


def _clean(text):
    """Collapse whitespace, keep line structure."""
    if not text:
        return ""
    lines = [re.sub(r"\s+", " ", ln).strip() for ln in text.split("\n")]
    return "\n".join(ln for ln in lines if ln)


def parse_case(html, source_url, level):
    """Extract case metadata from a case page (Elementor-based layout)."""
    soup = BeautifulSoup(html, "html.parser")

    # Title - in h2 inside entry-content (wrapped in span typically)
    title = None
    content = soup.find("div", class_=re.compile(r"entry-content"))
    if not content:
        content = soup.find("article") or soup
    for tag in content.find_all(["h1", "h2"]):
        t = tag.get_text(" ", strip=True)
        if t and not re.match(r"^(history|diagnosis|related)$", t.strip(":").strip(), re.I):
            title = re.sub(r"\s+", " ", t)
            break
    if not title and soup.title:
        title = soup.title.string.split(" - ")[0].strip()

    # Main ECG image - first real upload image inside the first tab content (History).
    # Fallback to any uploads image anywhere.
    image_url = None
    history_panel = None
    diagnosis_panel = None
    for panel in content.find_all("div", class_=re.compile(r"elementor-tab-content")):
        data_tab = panel.get("data-tab", "")
        if data_tab == "1":
            history_panel = panel
        elif data_tab == "2":
            diagnosis_panel = panel

    def _find_upload_img(scope):
        if not scope:
            return None
        for img in scope.find_all("img"):
            src = img.get("src") or ""
            data_src = img.get("data-src") or ""
            for candidate in (src, data_src):
                if "/uploads/" in candidate and candidate.lower().endswith(
                    (".png", ".jpg", ".jpeg")
                ):
                    return candidate
        return None

    image_url = _find_upload_img(history_panel) or _find_upload_img(content)

    history_text = _clean(history_panel.get_text("\n", strip=True)) if history_panel else ""
    diagnosis_text = _clean(diagnosis_panel.get_text("\n", strip=True)) if diagnosis_panel else ""

    # Fallback: if no Elementor tabs, use whole content and heuristically split
    if not diagnosis_text:
        raw = content.get_text("\n", strip=True)
        # Find "Diagnosis" header followed by text
        m = re.search(r"\n?Diagnosis\s*\n(.+?)(?:\nECG\s*ID|$)", raw, re.S | re.I)
        if m:
            diagnosis_text = _clean(m.group(1))
        mh = re.search(r"\n?History\s*\n(.+?)(?:\nDiagnosis|$)", raw, re.S | re.I)
        if mh and not history_text:
            history_text = _clean(mh.group(1))

    # Extract ECG ID (e.g., "ECG ID: E634")
    ecg_id = None
    page_text = content.get_text(" ", strip=True)
    id_match = re.search(r"ECG\s*ID[:\s]+([A-Z]?\d+)", page_text, re.I)
    if id_match:
        ecg_id = id_match.group(1)

    # Strip "ECG ID:..." from diagnosis text if present
    diagnosis_text = re.sub(r"ECG\s*ID[:\s]*[A-Z]?\d+", "", diagnosis_text, flags=re.I).strip()

    return {
        "id": ecg_id,
        "level": level,
        "title": title,
        "history": history_text,
        "diagnosis": diagnosis_text,
        "image_url": image_url,
        "source_url": source_url,
    }


def classify(diagnosis_text):
    """Assign category tags based on keyword rules."""
    if not diagnosis_text:
        return []
    tags = []
    for tag, patterns in CATEGORY_RULES:
        for pat in patterns:
            if re.search(pat, diagnosis_text, re.I):
                tags.append(tag)
                break
    return tags


def summarize_diagnosis(diagnosis_text):
    """Produce a short label (<=90 chars) from a diagnosis text.
    Uses the first line / first sentence, stripped of pleasantries."""
    if not diagnosis_text:
        return "Unknown"
    # Take first line; if too long, first sentence
    first_line = diagnosis_text.split("\n")[0].strip()
    first_line = re.sub(r"\s+", " ", first_line)
    # Remove leading bullet/number
    first_line = re.sub(r"^[-•\d\.\)]+\s*", "", first_line)
    if len(first_line) > 110:
        sent = re.split(r"(?<=[.!?])\s+", first_line)[0]
        first_line = sent
    return first_line[:150]


def scrape_level(session, level_slug):
    print(f"\n[{level_slug}] Fetching index...", flush=True)
    urls = collect_case_urls(session, level_slug)
    print(f"[{level_slug}] Found {len(urls)} cases", flush=True)

    cases = []
    level_num = level_slug if not level_slug.startswith("level") else int(level_slug[5:])

    def work(url):
        html = fetch(session, url)
        if not html:
            return None
        try:
            case = parse_case(html, url, level_num)
        except Exception as e:
            print(f"  parse error {url}: {e}", file=sys.stderr)
            return None
        if not case.get("image_url") or not case.get("diagnosis"):
            return None
        case["tags"] = classify(case["diagnosis"])
        case["short"] = summarize_diagnosis(case["diagnosis"])
        return case

    with ThreadPoolExecutor(max_workers=8) as ex:
        futures = {ex.submit(work, u): u for u in urls}
        for i, fut in enumerate(as_completed(futures), 1):
            res = fut.result()
            if res:
                cases.append(res)
            if i % 20 == 0:
                print(f"  [{level_slug}] {i}/{len(urls)} processed", flush=True)

    return cases


def main():
    session = get_session()
    all_cases = []
    for level in LEVELS:
        all_cases.extend(scrape_level(session, level))

    # Deduplicate by source_url
    seen = set()
    unique = []
    for c in all_cases:
        if c["source_url"] in seen:
            continue
        seen.add(c["source_url"])
        unique.append(c)

    # Sort by level then title for reproducibility
    unique.sort(key=lambda c: (str(c["level"]), c.get("title") or ""))

    # Build auxiliary pools by category tag
    pool_by_tag = {}
    for c in unique:
        for t in c["tags"]:
            pool_by_tag.setdefault(t, []).append(c["short"])
    # Deduplicate pool strings per tag (case-insensitive)
    for t in pool_by_tag:
        seen_s = set()
        out = []
        for s in pool_by_tag[t]:
            key = s.lower()
            if key in seen_s:
                continue
            seen_s.add(key)
            out.append(s)
        pool_by_tag[t] = out

    data = {
        "meta": {
            "source": "https://ecgmadesimple.ca",
            "total_cases": len(unique),
            "levels": sorted({str(c["level"]) for c in unique}),
        },
        "cases": unique,
        "pool_by_tag": pool_by_tag,
    }

    OUTPUT_FILE.write_text(json.dumps(data, ensure_ascii=False, indent=2))
    print(f"\nWrote {len(unique)} cases to {OUTPUT_FILE}")
    print(f"File size: {OUTPUT_FILE.stat().st_size / 1024:.1f} KB")

    # Print summary stats
    from collections import Counter
    tag_count = Counter()
    for c in unique:
        for t in c["tags"]:
            tag_count[t] += 1
    print("\nTag distribution:")
    for tag, n in tag_count.most_common():
        print(f"  {tag:22s} {n}")

    no_tag = [c for c in unique if not c["tags"]]
    print(f"\nCases with no tag: {len(no_tag)}")
    for c in no_tag[:5]:
        print(f"  {c['source_url']}  ->  {c['short'][:80]}")


if __name__ == "__main__":
    main()
