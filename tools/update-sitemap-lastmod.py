#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Refresh the <lastmod> values in sitemap.xml from real git history.

WHY THIS MATTERS
Google uses <lastmod> to decide which known URLs are worth re-crawling. A URL
whose lastmod is older than its real change date tells Google "nothing new
here", so a genuinely updated page can sit un-crawled.

TWO RULES THIS TOOL FOLLOWS
1. The date comes from git, never from the wall clock. A page is only "changed"
   when a commit says so, so lastmod can never drift into the future or move
   backwards.
2. Only commits that change something a visitor can see count. Site-wide
   plumbing commits (adding rel="preconnect", loading="lazy", img width/height,
   decoding, fetchpriority) touch every file but change no content. If those
   bumped lastmod, one harmless batch edit would stamp today's date on all 140
   URLs at once -- and a sitemap where every entry shares one date teaches
   Google that lastmod is noise. Pass --commits to use the raw commit date
   instead and skip this filtering.

Run after any content change, before committing:
    python tools/update-sitemap-lastmod.py            # dry run, shows the diff
    python tools/update-sitemap-lastmod.py --apply

Options:
    --date YYYY-MM-DD   force every entry to this date (rarely wanted)
    --commits           use the last commit date even if the diff was cosmetic
    --check             exit 1 if anything is stale (for CI / pre-commit)
"""
import os
import re
import subprocess
import sys

R = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SITE = 'https://icenmedical.com'
SITEMAP = os.path.join(R, 'sitemap.xml')

APPLY = '--apply' in sys.argv
CHECK = '--check' in sys.argv
RAW_COMMITS = '--commits' in sys.argv
FORCE = None
if '--date' in sys.argv:
    FORCE = sys.argv[sys.argv.index('--date') + 1]

# Attributes and tags that are plumbing, not content. Removing them lets a
# commit that only touched performance markup compare equal to the version
# before it.
COSMETIC_TAGS = [
    re.compile(r'<link[^>]*\brel="preconnect"[^>]*?/?>', re.I),
]
COSMETIC_ATTRS = [
    re.compile(r'\s(?:loading|decoding|fetchpriority)="[^"]*"', re.I),
    re.compile(r'\s(?:width|height)="\d+"', re.I),
]


def _norm(line):
    """Normalise a diff line so plumbing-only edits collapse to nothing."""
    for rx in COSMETIC_TAGS:
        line = rx.sub('', line)
    for rx in COSMETIC_ATTRS:
        line = rx.sub('', line)
    return ' '.join(line.split())


def git(*args, **kw):
    return subprocess.run(['git'] + list(args), capture_output=True,
                          text=True, encoding='utf-8', errors='replace',
                          cwd=R, **kw).stdout


def loc_to_path(loc):
    """Map a <loc> URL to the file that serves it.

    The host answers the extensionless form with 200 and 308-redirects the
    .html form, so sitemap URLs carry no extension. The files on disk do, and
    must be resolved back: "/about" -> "about.html", "/products/ultrasound/"
    -> "products/ultrasound/index.html".
    """
    rel = loc.replace(SITE + '/', '').strip('/')
    if rel == '':
        return 'index.html'
    if loc.endswith('/'):
        return rel + '/index.html'
    for cand in (rel, rel + '.html', rel + '/index.html'):
        if os.path.isfile(os.path.join(R, cand.replace('/', os.sep))):
            return cand
    return rel + '.html'


def all_patch_history(paths):
    """{path: [(date, removed_lines, added_lines)]} newest first.

    One `git log -p` for every file at once. Asking per file spawns 140 git
    processes and takes about a minute on this repo; the batched call returns
    the same data in a second or two.
    """
    out = git('log', '-p', '--no-color', '--no-ext-diff', '--no-textconv',
              '--format=@@@%ad', '--date=short', '--', *paths)
    want = set(paths)
    res = {p: [] for p in paths}
    date, cur = None, None
    for line in out.splitlines():
        if line.startswith('@@@'):
            date = line[3:].strip()
            cur = None
            continue
        if line.startswith('diff --git '):
            m = re.match(r'diff --git a/(.+) b/(.+)$', line)
            name = m.group(2) if m else None
            cur = None
            if name in want:
                cur = [date, [], []]
                res[name].append(cur)
            continue
        if cur is None:
            continue
        if line.startswith('+++') or line.startswith('---'):
            continue
        if line.startswith('+'):
            cur[2].append(line[1:])
        elif line.startswith('-'):
            cur[1].append(line[1:])
    return res


def _same_content(rem, add):
    """Compare a commit's removed block against its added block.

    Line-by-line comparison is wrong here: inserting two <link> tags before
    </head> often leaves the old line's tail and the new tail on different
    line boundaries, so identical text shows up as one removed line plus two
    added ones. Joining each side back into a single string and comparing the
    whitespace-collapsed result cancels that artifact out.
    """
    if not rem and not add:
        return True
    return _norm(''.join(rem)) == _norm(''.join(add))


def last_content_change(history):
    """Date of the newest commit whose diff was not purely cosmetic."""
    for date, rem, add in history:
        if RAW_COMMITS:
            return date
        if _same_content(rem, add):
            continue
        return date
    return None


def main():
    if not os.path.exists(SITEMAP):
        print(f"!! no sitemap at {SITEMAP}")
        return 1
    raw = open(SITEMAP, encoding='utf-8', newline='').read()
    entries = re.findall(r'<url>\s*<loc>(.*?)</loc>\s*<lastmod>(.*?)</lastmod>', raw)
    if not entries:
        print("!! no <loc>/<lastmod> pairs found")
        return 1

    paths = {}
    unmapped = []
    for loc, _ in entries:
        p = loc_to_path(loc)
        if not os.path.isfile(os.path.join(R, p.replace('/', os.sep))):
            unmapped.append((loc, p))
        else:
            paths[loc] = p
    history = {} if FORCE else all_patch_history(sorted(set(paths.values())))

    stale, missing = [], []
    new_raw = raw
    for loc, lm in entries:
        if loc not in paths:
            continue
        p = paths[loc]
        real = FORCE or last_content_change(history.get(p, []))
        if not real:
            missing.append(p)
            continue
        if real > lm:
            stale.append((p, lm, real))
            # the file writes <loc>...</loc><lastmod>...</lastmod> with no
            # whitespace in between, so match with \s* rather than a literal newline
            pat = (r'(<loc>' + re.escape(loc) + r'</loc>\s*<lastmod>)'
                   + re.escape(lm) + r'(</lastmod>)')
            new_raw, n = re.subn(pat, lambda m: m.group(1) + real + m.group(2),
                                 new_raw, count=1)
            if n == 0:
                print(f"   !! could not rewrite lastmod for {loc}")

    print(f"sitemap entries : {len(entries)}")
    print(f"resolved to file: {len(entries) - len(unmapped)}")
    print(f"stale lastmods  : {len(stale)}")
    print(f"no git date     : {len(missing)} {missing if missing else ''}")
    if unmapped:
        print(f"url with no file: {len(unmapped)}")
        for loc, p in unmapped:
            print(f"   {loc}  ->  {p} (missing)")
    print()
    for p, lm, real in stale:
        print(f"   {p:68s} {lm} -> {real}")

    if CHECK:
        return 1 if stale else 0

    if not APPLY:
        print("\n(dry run - re-run with --apply to write sitemap.xml)")
        return 0

    if stale:
        open(SITEMAP, 'w', encoding='utf-8', newline='').write(new_raw)
        print(f"\nupdated {len(stale)} lastmod value(s) in sitemap.xml")
    else:
        print("\nnothing to update")
    return 0


if __name__ == '__main__':
    sys.exit(main())
