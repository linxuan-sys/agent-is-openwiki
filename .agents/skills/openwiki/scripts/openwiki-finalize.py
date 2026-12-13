#!/usr/bin/env python3
"""Deterministic post-run pass over a generated OpenWiki directory.

Upstream OpenWiki does this work in harness code: src/okf/frontmatter.ts
(front matter), src/okf/index-sync.ts (directory indexes), and
src/agent/wiki-link-validator.ts (link integrity). This port has no runtime, so
the same work runs here as an explicit command step. Two more harness
gates are approximated the same way: claims evidence reconciliation against the
.openwiki-claims.db ledger (pass_claims) and a structural mermaid lint
(pass_mermaid) -- neither parses anything for real, both only annotate.

Two rules govern everything below:

1. Never fail. A finalizer that can break a documentation run is worse than one
   that skips a file, so this always exits 0.
2. Be idempotent. This runs inside the Step 2/Step 4 snapshot window, so any
   change on a no-op run would rewrite .last-update.json every time and defeat
   both the in-agent no-op check and hooks/openwiki-gate.sh.
"""
import argparse
import datetime
import fnmatch
import hashlib
import json
import pathlib
import re
import sqlite3
import sys
import urllib.parse

# Upstream EXCLUDED_FILES at v0.5.0 is {index.md, log.md, INSTRUCTIONS.md}.
# _plan.md stays as legacy defense (this port's earlier versions wrote one);
# _sidebar.md stays (OW-5: Docsify nav partial).
RESERVED = {"index.md", "log.md", "_plan.md", "_sidebar.md", "INSTRUCTIONS.md"}

# Printed on every run, including the early-exit paths. Installs go stale in
# ways nothing else makes visible: a hand-copied skill folder, a plugin cache
# pinned to an older version, a symlink pointing at a feature branch. Three
# incidents have now been an out-of-date copy doing the wrong thing in
# silence, the last being a 0.5.x finalizer regenerating an authored
# openwiki/experience/index.md and stamping its candidates. Nothing parses
# this script's stdout, so the banner is free to add and turns "why did it do
# that" into one line of output. Must match package.json --
# TestVersionBanner fails the build when it drifts.
VERSION = "0.9.30"

GENERATED_FIELD = "openwiki_generated"
FALLBACK_TYPE = "Reference"

# Directory names whose contents are never OpenWiki pages. The experience layer
# accumulates across runs from agent sessions instead of being regenerated from
# repository evidence, so every markdown-finding pass has to treat it as
# invisible: otherwise pass_frontmatter backfills it, pass_provenance stamps it,
# and pass_indexes both overwrites its authored index and links it from the root.
# decisions/ is the same kind of thing: ADRs are written by hand or by the
# openwiki-terms skill, never derived from code, so nothing may regenerate them.
# Matched by name at any depth, which is the cheap version -- a repository that
# genuinely wants a documented concept directory called "experience" or
# "decisions" has to pick another name.
EXCLUDED_DIRS = {"experience", "decisions"}

# Pages that live in the wiki but are not OpenWiki output: the glossary is
# authored (openwiki-terms skill or by hand) and has no repository evidence to
# derive from, so it stays out of every pass for the same reason as
# EXCLUDED_DIRS. Root only -- the skill keeps exactly one, and a nested
# concepts/glossary.md is ordinary documentation that must stay visible.
# Links *to* it still resolve: pass_links only requires the target to exist.
EXCLUDED_FILES = {"glossary.md"}


_IGNORE_CACHE = {}


def _ignore_patterns(wiki):
    """Patterns from `<wiki parent>/.openwikiignore`, or [] when absent.

    The skill documents that file as a read boundary for the whole run, so the
    structural passes honour it too: an ignored path is never migrated,
    stamped, linked or indexed. A gitignore-style subset is enough here --
    `dir/` prefixes, globs, `#` comments, leading `/`.
    """
    path = wiki.resolve().parent / ".openwikiignore"
    try:
        mtime = path.stat().st_mtime_ns
    except OSError:
        return []
    cached = _IGNORE_CACHE.get(str(path))
    if cached is not None and cached[0] == mtime:
        return cached[1]
    try:
        text = path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return []
    patterns = [line.strip() for line in text.splitlines()
                if line.strip() and not line.lstrip().startswith("#")]
    _IGNORE_CACHE[str(path)] = (mtime, patterns)
    return patterns


def _ignore_hit(path, wiki, patterns):
    """True when a wiki path matches the ignore file, by wiki- or repo-relative form."""
    if not patterns:
        return False
    try:
        wiki_rel = path.resolve().relative_to(wiki.resolve()).as_posix()
    except (ValueError, OSError):
        return False
    candidates = (wiki_rel, wiki.resolve().name + "/" + wiki_rel)
    for pattern in patterns:
        target = pattern.lstrip("/")
        if target.startswith("./"):
            target = target[2:]
        as_dir = target.endswith("/")
        target = target.rstrip("/")
        for candidate in candidates:
            if as_dir:
                if candidate == target or candidate.startswith(target + "/"):
                    return True
            elif (fnmatch.fnmatch(candidate, target)
                  or fnmatch.fnmatch(candidate.rsplit("/", 1)[-1], target)):
                return True
    return False


def _excluded_page(path, wiki):
    """True for an authored root-level page, which no pass may touch."""
    return path.name in EXCLUDED_FILES and path.parent.resolve() == wiki.resolve()


def split_frontmatter(text):
    """Split leading YAML front matter. Returns (fields_text, body).

    fields_text is None when there is no well-formed block, in which case body
    is the untouched input. Handles both LF and CRLF line endings.
    """
    # Detect opening delimiter and line ending style
    if text.startswith("---\n"):
        newline = "\n"
        open_len = 4
    elif text.startswith("---\r\n"):
        newline = "\r\n"
        open_len = 5
    else:
        return None, text

    # Find closing delimiter using the same line ending. Start one newline
    # before the opening delimiter's end so an empty block (`---\n---\n`)
    # closes on the opening line's own newline.
    closing_start = newline + "---" + newline
    end = text.find(closing_start, open_len - len(newline))
    if end == -1:
        return None, text

    # Return fields (from after opening to before closing including newline before ---)
    # and body (from after closing)
    return text[open_len:end + len(newline)], text[end + len(closing_start):]


def parse_fields(fields_text):
    """Parse top-level scalar keys. Nested and comment lines are left opaque.

    This is deliberately not a YAML parser: OKF front matter is a flat block,
    and anything we do not understand must survive untouched rather than be
    reserialized.
    """
    out = {}
    for line in (fields_text or "").splitlines():
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        if line[:1] in (" ", "\t"):
            continue
        if ":" not in line:
            continue
        key, value = line.split(":", 1)
        out[key.strip()] = value.strip()
    return out


def derive_title(body):
    for line in body.splitlines():
        if line.startswith("# "):
            return line[2:].strip() or None
    return None


FENCE = "`" * 3  # written this way so the literal cannot close a Markdown fence


def derive_description(body):
    """First prose line: not a heading, list, fence, or table row."""
    in_fence = False
    for line in body.splitlines():
        stripped = line.strip()
        if stripped.startswith(FENCE):
            in_fence = not in_fence
            continue
        if in_fence or not stripped:
            continue
        if stripped[0] in "#-*>|":
            continue
        if re.match(r"(?:\d+\.|\+)", stripped):
            continue
        return stripped
    return None


def _escape(value):
    """Quote a scalar when YAML would otherwise misread it."""
    if value and (value[0] in "[{&*!|>%@`\"'" or ": " in value or value.endswith(":")):
        return '"%s"' % value.replace('"', '\\"')
    return value


def ensure_frontmatter(text, fallback_title):
    """Return text guaranteed to carry an OKF block with a `type`.

    Existing blocks are preserved verbatim; only a missing `type` is injected.
    Rewriting a valid block would violate OKF's round-trip requirement for
    producer-defined fields. Line endings (LF/CRLF) are preserved.
    """
    fields_text, body = split_frontmatter(text)

    if fields_text is not None:
        if parse_fields(fields_text).get("type"):
            return text

        # Determine line ending from the opening delimiter, so an empty block
        # (whose fields_text carries no newline) keeps the document's style.
        newline = "\r\n" if text.startswith("---\r\n") else "\n"

        lines = fields_text.split(newline)
        if lines and lines[-1] == "":
            lines.pop()
        type_idx = [i for i, l in enumerate(lines) if re.match(r"type\s*:", l)]
        empty_idx = [i for i in type_idx if not lines[i].split(":", 1)[1].strip()]
        if empty_idx:
            # An empty `type:` line is filled in place (or dropped when a real
            # type already exists), never duplicated by a second injection.
            keep = None if any(i not in empty_idx for i in type_idx) else empty_idx[0]
            for j in reversed(empty_idx):
                if j == keep:
                    lines[j] = "type: %s" % FALLBACK_TYPE
                else:
                    del lines[j]
            if not any(_is_key_line(l, GENERATED_FIELD) for l in lines):
                lines.append("%s: true" % GENERATED_FIELD)
            return ("---" + newline + newline.join(lines) + newline
                    + "---" + newline + body)

        injected = "type: %s%s%s: true%s" % (FALLBACK_TYPE, newline, GENERATED_FIELD, newline)
        return "---" + newline + injected + fields_text + "---" + newline + body

    title = derive_title(body) or fallback_title
    description = derive_description(body)

    # Determine line ending from body
    if "\r\n" in body:
        newline = "\r\n"
    else:
        newline = "\n"

    lines = ["---", "type: %s" % FALLBACK_TYPE, "title: %s" % _escape(title)]
    if description:
        lines.append("description: %s" % _escape(description))
    lines += ["%s: true" % GENERATED_FIELD, "---", ""]
    return newline.join(lines) + newline + body.lstrip("\r\n")


def read_text_or_none(path):
    """Read a file with newline="" (see module docstring), or return None
    when it is not decodable text.

    One unreadable file must not cost the whole wiki its finalize pass.
    """
    try:
        with open(path, encoding="utf-8", newline="") as f:
            return f.read()
    except (OSError, UnicodeDecodeError) as exc:
        print("openwiki-finalize: skipping %s (%s)" % (path, exc.__class__.__name__))
        return None


def write_text_or_skip(path, content):
    """Write a file with newline="" (see module docstring), reporting and
    continuing on failure instead of raising.

    One unwritable file (read-only, permissions, missing parent) must not
    cost the whole wiki its finalize pass -- the same guarantee
    read_text_or_none gives reads. Returns True on success, False on skip.
    """
    try:
        with open(path, "w", encoding="utf-8", newline="") as f:
            f.write(content)
        return True
    except OSError as exc:
        print("openwiki-finalize: skipping write to %s (%s)" % (path, exc.__class__.__name__))
        return False


def _iter_dirs(root):
    """Yield root and every subdirectory beneath it, never descending into a
    symlinked directory.

    A symlinked directory can point anywhere (including outside the wiki),
    so every markdown-finding pass must treat it -- and everything beneath
    it -- as invisible, consistently with pass_indexes never writing an
    index.md into one. Never following a symlink also makes a symlink loop
    structurally impossible to hang on: a loop is made entirely of
    symlinks, and none of them are ever traversed.
    """
    yield root
    try:
        children = sorted(root.iterdir(), key=lambda p: p.name)
    except OSError:
        return
    patterns = _ignore_patterns(root)
    for child in children:
        try:
            is_real_dir = child.is_dir() and not child.is_symlink()
        except OSError:
            continue
        if (is_real_dir and child.name not in EXCLUDED_DIRS
                and not _ignore_hit(child, root, patterns)):
            yield from _iter_dirs(child)


def markdown_files(wiki):
    files = []
    patterns = _ignore_patterns(wiki)
    for directory in _iter_dirs(wiki):
        try:
            children = directory.iterdir()
        except OSError:
            continue
        files.extend(
            child for child in children
            if child.suffix == ".md" and child.is_file()
            and not _excluded_page(child, wiki)
            and not _ignore_hit(child, wiki, patterns)
        )
    return sorted(files)


def pass_frontmatter(wiki):
    """Backfill OKF front matter. Returns the list of changed paths."""
    changed = []
    for path in markdown_files(wiki):
        if path.name in RESERVED:
            continue
        text = read_text_or_none(path)
        if text is None:
            continue
        updated = ensure_frontmatter(text, path.stem.replace("-", " ").title())
        if updated != text and write_text_or_skip(path, updated):
            changed.append(str(path))
    return changed


ROOT_INDEX_FRONTMATTER = '---\nokf_version: "0.2"\n---\n\n'


def index_label(path):
    """Human label for an index entry: the page's H1, else its filename."""
    try:
        _, body = split_frontmatter(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError):
        return path.stem.replace("-", " ").title()
    return derive_title(body) or path.stem.replace("-", " ").title()


def _escape_label(label):
    return label.replace("[", "\\[").replace("]", "\\]")


def _has_real_markdown(directory, wiki):
    """Check if directory has any non-reserved markdown files.

    Never descends into a symlinked subdirectory -- see _iter_dirs -- so a
    directory whose only markdown lives behind a symlink is correctly
    reported as empty, matching pass_indexes' refusal to write through
    that symlink.
    """
    for d in _iter_dirs(directory):
        try:
            children = d.iterdir()
        except OSError:
            continue
        for child in children:
            if child.suffix == ".md" and child.is_file() and child.name not in RESERVED \
                    and not _excluded_page(child, wiki):
                return True
    return False


_HREF_UNSAFE = " ()"


def _encode_href(name):
    """Percent-encode characters that would break a Markdown destination.

    Applies only to hrefs this script authors itself (index entries), never
    to hand-written prose links -- there, truncating an unbalanced paren
    is existing, correct behavior and stays parked. A literal `(` or `)`
    ends a Markdown destination early and a space splits it from an
    optional title, so a self-generated href for `foo(1).md` must encode
    them or the link it authors is broken from the moment it is written.
    """
    return "".join("%%%02X" % ord(c) if c in _HREF_UNSAFE else c for c in name)


def render_index(directory, wiki):
    """Render a directory index. Deterministic: entries are sorted by href."""
    is_root = directory.resolve() == wiki.resolve()
    entries = []
    for child in sorted(directory.iterdir(), key=lambda p: p.name):
        if child.is_dir() and not child.is_symlink():
            if child.name in EXCLUDED_DIRS:
                # The exclusion stops this script WRITING inside the layer; it
                # must not make the layer unreachable. A knowledge base that
                # accumulates across runs and that nothing links to is a
                # knowledge base nobody reads, so a root-level excluded
                # directory earns exactly one fixed entry pointing at the
                # index the observe skill authors -- which no pass rewrites.
                #
                # Two conditions, both load-bearing. The index.md must exist,
                # because this is a link the script authors and pass_links
                # runs right after pass_indexes: linking a missing target
                # would annotate the root index as broken on the same run.
                # And _has_real_markdown must hold, so an index-only stub is
                # treated like any other empty directory rather than
                # advertising a layer with nothing behind it.
                #
                # Root-level only. A nested experience/ is the accident the
                # exclusion exists to catch, and report_excluded_dirs warns
                # about it; linking one would legitimize the mistake.
                if (is_root
                        and (child / "index.md").is_file()
                        and _has_real_markdown(child, wiki)):
                    entries.append((
                        "%s/index.md" % _encode_href(child.name),
                        child.name.replace("-", " ").title(),
                    ))
                continue
            if _has_real_markdown(child, wiki):
                entries.append((
                    "%s/index.md" % _encode_href(child.name),
                    child.name.replace("-", " ").title(),
                ))
        # The excluded page earns no index entry on purpose, unlike an excluded
        # directory: it is a single authored file, the session notice names its
        # path, and the view graph reads the disk, so it stays reachable without
        # a generated link -- and a generated link is exactly what must never
        # point at content no pass validates.
        elif child.suffix == ".md" and child.name not in RESERVED \
                and not _excluded_page(child, wiki):
            entries.append((_encode_href(child.name), index_label(child)))

    is_root = directory.resolve() == wiki.resolve()
    title = "OpenWiki" if is_root else directory.name.replace("-", " ").title()
    lines = ["# %s" % title, ""]
    lines += ["- [%s](%s)" % (_escape_label(label), href)
              for href, label in sorted(entries)]
    body = "\n".join(lines) + "\n"
    return (ROOT_INDEX_FRONTMATTER + body) if is_root else body


def pass_indexes(wiki):
    """Generate index.md for the wiki root and every directory holding pages."""
    changed = []
    orphans = []
    # A symlinked directory can point outside the wiki (e.g.
    # openwiki/linkdir -> ../outside); writing its index.md would then land
    # outside openwiki/, violating the "writes only inside openwiki/"
    # guarantee. _iter_dirs never descends into one, so it is invisible here
    # exactly as it is to _has_real_markdown and render_index above -- and a
    # symlink loop can never be walked into in the first place.
    directories = sorted(_iter_dirs(wiki), key=str)
    for directory in directories:
        target = directory / "index.md"

        # Check if directory has real (non-reserved) markdown
        if not _has_real_markdown(directory, wiki):
            # If index.md exists but directory has no real pages, it's orphaned
            if target.exists():
                orphans.append(str(target))
            continue

        rendered = render_index(directory, wiki)
        existing = read_text_or_none(target) if target.exists() else None

        if existing != rendered and write_text_or_skip(target, rendered):
            changed.append(str(target))

    # Report orphaned indexes
    for orphan in orphans:
        print("openwiki-finalize: orphaned index (no pages remain): %s" % orphan)

    return changed


def report_excluded_dirs(wiki):
    """Report every excluded directory that actually holds markdown, except
    one sitting directly at the wiki root.

    _iter_dirs makes EXCLUDED_DIRS invisible to every pass so it can never be
    regenerated. An excluded directory directly under the wiki root (the
    committed openwiki/experience/) is intentional and documented -- it is
    the feature -- so warning about it on every healthy run would be noise
    that trains people to skip the message, burying the case this pass exists
    to catch: the same directory name reappearing somewhere unexpected, e.g.
    openwiki/concepts/experience/design.md, silently dropping that page with
    no trace. This walks the wiki's real directories itself, ignoring the
    exclusion, purely to look -- never to write, so it cannot affect
    idempotence -- and returns one message per excluded directory NOT at the
    wiki root that contains at least one real (non-reserved) markdown file,
    matching pass_indexes' `orphaned index` diagnostic shape.
    """
    warnings = []
    root = wiki.resolve()
    stack = [wiki]
    while stack:
        directory = stack.pop()
        at_root = directory.resolve() == root
        try:
            children = sorted(directory.iterdir(), key=lambda p: p.name)
        except OSError:
            continue
        for child in children:
            try:
                is_real_dir = child.is_dir() and not child.is_symlink()
            except OSError:
                continue
            if not is_real_dir:
                continue
            if child.name in EXCLUDED_DIRS:
                if not at_root and _has_real_markdown(child, wiki):
                    warnings.append(
                        "openwiki-finalize: excluded directory has markdown "
                        "(dropped, not regenerated): %s" % child)
                # Do not descend further -- the whole subtree is excluded,
                # exactly as _iter_dirs treats it.
                continue
            stack.append(child)
    warnings.sort()
    return warnings


MARKER_PREFIX = "openwiki: broken internal link"
# LINK_RE does not match nested brackets like [a [b] c](url); such links go unflagged.
# A missed annotation is benign. Handling arbitrary nesting would require a full Markdown
# parser and risks false positives, which corrupt good content.
LINK_RE = re.compile(r"\[(?P<text>[^\]]*)\]\((?P<href>[^)\s]+)\)")
ATX_RE = re.compile(r"^(#{1,6})\s+(.*)$", re.M)


def slugify(heading, collapse=True):
    """GitHub-style anchor slug: lowercase, punctuation dropped, then one
    hyphen per whitespace run (or, with collapse=False, per character).

    Collapsing and not collapsing both matter: dropping punctuation between
    words leaves the spaces that surrounded it, and GitHub hyphenates each one,
    so "Install - a b" is "install--a-b". Both spellings are accepted so a
    correct anchor is never annotated as broken.
    """
    text = re.sub(r"[^\w\s-]", "", heading.strip().lower())
    return re.sub(r"[\s]+" if collapse else r"\s", "-", text).strip("-")


def slugify_uncollapsed(heading):
    """One hyphen per whitespace character rather than per run."""
    return slugify(heading, collapse=False)


def headings(text):
    """Return set of GitHub-style disambiguated heading slugs.

    When multiple headings slugify identically, they are numbered:
    first is 'dup', second is 'dup-1', third is 'dup-2', etc.
    """
    _, body = split_frontmatter(text)
    slugs = []
    seen = {}
    for m in ATX_RE.finditer(body):
        slug = slugify(m.group(2))
        if slug not in seen:
            seen[slug] = 0
            slugs.append(slug)
        else:
            seen[slug] += 1
            slugs.append(f"{slug}-{seen[slug]}")
        # Accept the uncollapsed spelling of the same heading. Only ever
        # additive, so it can widen what passes but never narrow it.
        alt = slugify_uncollapsed(m.group(2))
        if alt != slug:
            slugs.append(alt)
    return set(slugs)


_MARKER_LINE_RE = re.compile(r"^[ \t]*<!--\s*%s[^\n]*?-->\r?$" % re.escape(MARKER_PREFIX))


def _drop_marker_lines(lines, marker_res):
    """Drop full-line markers matching any of marker_res, outside fences only.

    A marker-shaped HTML comment inside a fenced code block is content (e.g. a
    page documenting the marker format itself), not a stale annotation, and
    must survive untouched. Every real marker occupies a full line of its own
    (see pass_links), so removal is line-based, using the same fence-tracking
    rule as the link-scanning pass below (a fence closes only with the
    character that opened it).
    """
    fence_char = None
    kept = []
    for line in lines:
        stripped = line.lstrip()
        is_fence_delim = stripped.startswith("```") or stripped.startswith("~~~")

        if fence_char is None and any(rx.match(line) for rx in marker_res):
            continue

        kept.append(line)

        if is_fence_delim:
            fence_type = "```" if stripped.startswith("```") else "~~~"
            if fence_char is None:
                fence_char = fence_type[0]
            elif fence_type[0] == fence_char:
                fence_char = None

    return kept


def strip_markers_from_body(body):
    """Remove previously written broken-link markers from a body, but only
    outside fences. Returns (body, had_markers)."""
    lines = body.split("\n")
    kept = _drop_marker_lines(lines, [_MARKER_LINE_RE])
    return "\n".join(kept), len(kept) != len(lines)


def _is_internal(href):
    if href.startswith(("http://", "https://", "mailto:", "//", "#", "/")):
        return False
    return True


def pass_links(wiki):
    """Annotate broken relative links and anchors. Returns changed paths."""
    changed = []
    for path in markdown_files(wiki):
        original = read_text_or_none(path)
        if original is None:
            continue
        # Split frontmatter from body so we only process body links, and so
        # marker stripping never has to reason about the front matter block.
        fm_text, original_body = split_frontmatter(original)
        had_frontmatter = fm_text is not None

        body, had_markers = strip_markers_from_body(original_body)

        found_problem = False
        out_lines = []
        fence_char = None  # Track which fence character (` or ~) opened current fence

        # split("\n"), not splitlines(): split is lossless on trailing
        # newlines, so an untouched file round-trips byte-identically.
        body_lines = body.split("\n")
        for line in body_lines:
            # Track fence state: only match fences at line start (possibly after indent)
            stripped = line.lstrip()
            if stripped.startswith("```") or stripped.startswith("~~~"):
                # Determine which fence character this line has
                fence_type = "```" if stripped.startswith("```") else "~~~"
                if fence_char is None:
                    # Opening a new fence
                    fence_char = fence_type[0]
                elif fence_type[0] == fence_char:
                    # Closing the current fence (must match opening character)
                    fence_char = None

            out_lines.append(line)
            problems = []

            # Only process links outside of fenced code blocks
            if fence_char is None:
                for match in LINK_RE.finditer(line):
                    href = match.group("href")
                    if not _is_internal(href):
                        continue
                    target_part, _, anchor = href.partition("#")
                    if not target_part:
                        continue
                    # Undo the percent-encoding render_index applies to its own
                    # generated hrefs (e.g. "foo%281%29.md" -> "foo(1).md") so
                    # a self-authored link resolves against the real filename.
                    target = (path.parent / urllib.parse.unquote(target_part)).resolve()
                    if not target.exists():
                        problems.append((href, "target not found"))
                        continue
                    if anchor and target.suffix == ".md":
                        try:
                            with open(target, encoding="utf-8", newline="") as f:
                                target_text = f.read()
                        except (OSError, UnicodeDecodeError):
                            problems.append((href, "heading anchor not found"))
                            continue
                        if slugify(urllib.parse.unquote(anchor)) not in headings(target_text):
                            problems.append((href, "heading anchor not found"))

            indent = line[: len(line) - len(line.lstrip())]
            for href, reason in problems:
                found_problem = True
                marker = "%s<!-- %s: %s - %s -->" % (indent, MARKER_PREFIX, href, reason)
                # Match the line ending of the preceding line (which was just appended)
                if out_lines and out_lines[-1].endswith("\r"):
                    marker += "\r"
                out_lines.append(marker)

        # A file with nothing to say is left completely alone. Normalizing it
        # would count as a change and break the no-op contract.
        if not found_problem and not had_markers:
            continue

        # Reconstruct with proper line ending handling (preserve LF vs CRLF)
        updated_body = "\n".join(out_lines)
        if had_frontmatter:
            # Detect line ending from fm_text to preserve LF vs CRLF
            if fm_text.endswith("\r\n"):
                newline = "\r\n"
            else:
                newline = "\n"
            updated = f"---{newline}{fm_text}---{newline}{updated_body}"
        else:
            updated = updated_body

        if updated != original and write_text_or_skip(path, updated):
            changed.append(str(path))
    return changed


MERMAID_MARKER_PREFIX = "openwiki: mermaid parse failed"
_MERMAID_MARKER_RE = re.compile(
    r"^[ \t]*<!--\s*%s:[^\n]*?-->\r?$" % re.escape(MERMAID_MARKER_PREFIX))

# Upstream hands the fence to the real mermaid parser; this port has no
# runtime, so the gate is a structural approximation: recognize the opening
# keyword, then check the shapes each diagram family writes on one line.
MERMAID_TYPES = {
    "flowchart", "flowchart-elk", "graph", "sequenceDiagram", "stateDiagram",
    "stateDiagram-v2", "erDiagram", "classDiagram", "gantt", "pie", "journey",
    "mindmap", "timeline", "quadrantChart", "xychart-beta", "xychart",
    "sankey-beta", "sankey", "C4Context", "C4Container", "C4Component",
    "C4Dynamic", "C4Deployment", "requirementDiagram", "gitGraph",
    "block-beta", "architecture-beta", "packet-beta", "kanban", "radar",
    "treemap", "info",
}

# Families whose braces are not per-line delimiters: classDiagram,
# stateDiagram, requirementDiagram, C4 and block-beta open a block on one line
# and close it on another, and erDiagram's cardinality glyphs (||--o{, }o--||)
# are unbalanced on purpose. sequenceDiagram message text is free prose, so
# its parentheses are not delimiters either. A per-line balance rule would
# degrade correct diagrams, which is the one outcome this pass must never
# produce.
MERMAID_BLOCK_TYPES = {
    "classDiagram", "stateDiagram", "stateDiagram-v2", "erDiagram",
    "requirementDiagram", "C4Context", "C4Container", "C4Component",
    "C4Dynamic", "C4Deployment", "block-beta", "architecture-beta",
    "sequenceDiagram",
}

MERMAID_FLOW_TYPES = {"flowchart", "flowchart-elk", "graph"}
# Every arrow/link shape mermaid accepts between two nodes: plain, thick,
# dotted (with or without a label), open, cross/circle ends and bidirectional.
# `.->` also covers the labelled dotted form `A -. text .-> B`.
_FLOW_EDGES = ("-->", "---", "-.->", ".->", "==>", "===", "--x", "--o",
               "<-->", "-.-")
# Statements that are not edges: a subgraph header, a styling directive, or a
# bare node declaration such as `A[Start]` are all legal without an arrow.
_FLOW_KEYWORDS = {
    "subgraph", "end", "direction", "classdef", "class", "style", "click",
    "linkstyle", "callback", "link", "acctitle", "accdescr",
}
_FLOW_NODE_RE = re.compile(
    r"^[\w-]+(?:\[[^\n]*\]|\([^\n]*\)|\{[^\n]*\}|>[^\n]*\])?(?:::[\w-]+)?$")
# Sequence arrows: solid/dashed, open or closed head, cross and async ends
# (-x, --x, -), --)). A plain substring test would miss the last four.
_SEQ_ARROW_RE = re.compile(r"-{1,2}(?:>>?|[x)])")
# Edge labels are free text: `A -->|yes (ok)| B` and `A -. retry (1) .-> B`
# carry parentheses that belong to the label, not to the diagram syntax, so
# they are stripped before the per-line bracket balance runs.
_FLOW_EDGE_LABEL_RE = re.compile(r"\|[^|\n]*\|")
_FLOW_DOT_LABEL_RE = re.compile(r"-\.[^\n]*?\.->")


def _flow_core(line):
    """The line with edge-label spans removed, for bracket balancing only."""
    return _FLOW_EDGE_LABEL_RE.sub("|", _FLOW_DOT_LABEL_RE.sub("-.->", line))
_SEQ_KEYWORDS = {
    "participant", "actor", "note", "loop", "alt", "else", "opt", "par", "and",
    "rect", "end", "activate", "deactivate", "autonumber", "title", "box",
    "critical", "option", "break", "create", "destroy", "link", "links",
    "class", "style", "classdef", "click", "callback", "acctitle", "accdescr",
    "properties", "details", "state", "direction",
}


def _comment_safe(value):
    """Collapse to one line and drop any '-->' that would close the marker early."""
    return " ".join(str(value).split()).replace("-->", "->")


def _rebuild(fm_text, body):
    """Reattach front matter, preserving its LF/CRLF style (see pass_links)."""
    if fm_text is None:
        return body
    newline = "\r\n" if fm_text.endswith("\r\n") else "\n"
    return "---%s%s---%s%s" % (newline, fm_text, newline, body)


def _fence_spans(lines):
    """(open_idx, close_idx, info, indent) per fenced block.

    Same fence rule as pass_links: a fence closes only with the character that
    opened it. An unterminated fence runs to the end of the body.
    """
    spans = []
    fence_char = None
    start = 0
    info = ""
    indent = ""
    for i, line in enumerate(lines):
        stripped = line.lstrip()
        if not (stripped.startswith("```") or stripped.startswith("~~~")):
            continue
        if fence_char is None:
            fence_char = stripped[0]
            start = i
            indent = line[: len(line) - len(stripped)]
            info = stripped[3:].strip()
        elif stripped[0] == fence_char:
            spans.append((start, i, info, indent))
            fence_char = None
    if fence_char is not None:
        spans.append((start, len(lines), info, indent))
    return spans


def _brackets_balanced(line):
    """Per-line ()/[]/{} balance, ignoring double-quoted spans.

    Only `"` opens a string: mermaid quotes with double quotes, and treating
    `'` as a delimiter would flag every message containing an apostrophe.
    """
    pairs = {")": "(", "]": "[", "}": "{"}
    stack = []
    quoted = False
    for ch in line:
        if quoted:
            if ch == '"':
                quoted = False
        elif ch == '"':
            quoted = True
        elif ch in "([{":
            stack.append(ch)
        elif ch in ")]}":
            if not stack or stack.pop() != pairs[ch]:
                return False
    return not stack


def lint_mermaid(lines):
    """Single-line English reason the fence cannot parse, or None when sound."""
    stmts = [(i, line.strip()) for i, line in enumerate(lines)]
    stmts = [(i, line) for i, line in stmts if line and not line.startswith("%%")]
    if not stmts:
        return "empty diagram"
    head_idx, head = stmts[0]
    keyword = re.split(r"[\s:({\[]", head, maxsplit=1)[0]
    if keyword not in MERMAID_TYPES:
        return "unknown diagram type: %s" % _comment_safe(keyword[:40])
    for i, line in stmts[1:]:
        if keyword not in MERMAID_BLOCK_TYPES:
            core = _flow_core(line) if keyword in MERMAID_FLOW_TYPES else line
            if not _brackets_balanced(core):
                return "unbalanced brackets at diagram line %d" % (i + 1)
        first = re.split(r"\s", line, maxsplit=1)[0].lower()
        if keyword == "sequenceDiagram":
            if first not in _SEQ_KEYWORDS and not _SEQ_ARROW_RE.search(line):
                return "sequence message without an arrow at diagram line %d" % (i + 1)
        elif keyword in MERMAID_FLOW_TYPES:
            if line.rstrip().endswith(_FLOW_EDGES):
                # 行尾悬空的箭头（`A -->` 后面什么都没接）是手写流程图最常见
                # 的坏法，mermaid 渲染器直接报错，而单看括号与节点形状都合法。
                return "dangling edge at diagram line %d" % (i + 1)
            if (first not in _FLOW_KEYWORDS and not _FLOW_NODE_RE.match(line)
                    and not any(edge in line for edge in _FLOW_EDGES)):
                return "flowchart statement without an edge at diagram line %d" % (i + 1)
    return None


def pass_mermaid(wiki):
    """Degrade unparseable mermaid fences to text, annotating why. Returns
    changed paths. A fence already carrying the marker is left for the worker
    that owns it, so a second run is a byte-identical no-op."""
    changed = []
    for path in markdown_files(wiki):
        text = read_text_or_none(path)
        if text is None:
            continue
        fm_text, body = split_frontmatter(text)
        lines = body.split("\n")
        replace = {}
        insert = {}
        for open_idx, close_idx, info, indent in _fence_spans(lines):
            if info != "mermaid":
                continue
            reason = lint_mermaid(lines[open_idx + 1:close_idx])
            if reason is None:
                continue
            opener = lines[open_idx]
            cr = "\r" if opener.endswith("\r") else ""
            replace[open_idx] = indent + opener.lstrip()[:3] + "text" + cr
            prev = lines[open_idx - 1] if open_idx else ""
            if not _MERMAID_MARKER_RE.match(prev):
                insert[open_idx] = "%s<!-- %s: %s -->%s" % (
                    indent, MERMAID_MARKER_PREFIX, reason, cr)
        if not replace:
            continue
        out = []
        for i, line in enumerate(lines):
            if i in insert:
                out.append(insert[i])
            out.append(replace.get(i, line))
        updated = _rebuild(fm_text, "\n".join(out))
        if updated != text and write_text_or_skip(path, updated):
            changed.append(str(path))
    return changed


STATE_FILENAME = ".openwiki-run.json"


def state_path_for(wiki):
    """Repo-root provenance state: the directory holding the wiki, mirroring
    the `.run.json` beside the wiki rather than inside it."""
    return wiki.resolve().parent / STATE_FILENAME


_GENERATED_RE = re.compile(
    r"^\s*generated:\s*\{\s*by:\s*(?P<by>\"[^\"]*\"|[^,}]+?)\s*"
    r"(?:,\s*at:\s*(?P<at>[^}]+?)\s*)?\}\s*$"
)


def _by_scalar(by):
    """Quote a producer id YAML would otherwise misread (flow glyphs or ': ').

    Plain model ids stay bare, matching the reference rendering byte for byte.
    """
    if any(c in by for c in "{}[]") or ": " in by:
        return '"%s"' % by.replace('"', '\\"')
    return by


def _unquote_scalar(value):
    value = value.strip()
    if value.startswith('"') and value.endswith('"') and len(value) >= 2:
        return value[1:-1].replace('\\"', '"')
    return value.strip("'\"")


def read_generated_event(text):
    """Parse a valid `generated: { by, at? }` flow mapping from front matter.

    Returns a dict, or None when the page has no block or no valid mapping.
    """
    fields_text, _ = split_frontmatter(text)
    if fields_text is None:
        return None
    for line in fields_text.splitlines():
        m = _GENERATED_RE.match(line)
        if m:
            by = _unquote_scalar(m.group("by"))
            at = _unquote_scalar(m.group("at") or "") or None
            if by:
                return {"by": by, "at": at} if at else {"by": by}
    return None


def _is_key_line(line, key):
    """Whether a front-matter line assigns the top-level `key`."""
    stripped = line.strip()
    return (stripped == key or stripped.startswith(key + ":")
            or stripped.startswith(key + " :"))


def _split_fields(text):
    """Return (newline, field_lines, body) for a document known to carry a
    front matter block."""
    fields_text, body = split_frontmatter(text)
    newline = "\r\n" if "\r\n" in fields_text else "\n"
    lines = fields_text.split(newline)
    if lines and lines[-1] == "":
        lines.pop()
    return newline, lines, body


def _render_fields(newline, lines, body):
    """Reassemble a document from its front matter lines and body."""
    return "---" + newline + newline.join(lines) + newline + "---" + newline + body


def set_generated_event(text, by, at):
    """Set or replace the `generated: { by, at }` flow mapping.

    Upstream's exact rendering: a single-line flow mapping. Replaced in place,
    appended at the end of the block when absent, so positions are stable.
    """
    line = ("generated: { by: %s }" % _by_scalar(by) if at is None
            else "generated: { by: %s, at: %s }" % (_by_scalar(by), at))
    fields_text, body = split_frontmatter(text)
    if fields_text is None:
        # No block at all (migrate normally guarantees one); create minimal.
        return "---\n%s\n---\n\n%s" % (line, body.lstrip("\r\n"))
    newline, lines, body = _split_fields(text)
    out, seen = [], False
    for candidate in lines:
        if _is_key_line(candidate, "generated"):
            out.append(line)
            seen = True
        else:
            out.append(candidate)
    if not seen:
        out.append(line)
    return _render_fields(newline, out, body)


def remove_field(text, key):
    """Drop every top-level `key:` line from the front matter block."""
    fields_text, _ = split_frontmatter(text)
    if fields_text is None:
        return text
    newline, lines, body = _split_fields(text)
    return _render_fields(newline, [l for l in lines if not _is_key_line(l, key)], body)


def canonicalize_terminal(text):
    """Upstream `canonicalizeChangedConcept`: changed pages end in exactly one
    LF. Nothing else is touched."""
    return re.sub(r"[\r\n]*\Z", "", text) + "\n"


def restore_generated_event(text, prior):
    """Unchanged body: put back the pre-run event when the agent removed or
    altered it; remove any stamp when the page was previously unstamped."""
    current = read_generated_event(text)
    if prior is None:
        return text if current is None else remove_field(text, "generated")
    if (current and current.get("by") == prior.get("by")
            and current.get("at") == prior.get("at")):
        return text
    return set_generated_event(text, prior["by"], prior.get("at"))


def repair_frontmatter(text):
    """Minimal OKF repair: drop an unparseable `generated` line and empty
    optional scalars. `openwiki_translation_pending` — a code-managed marker —
    is never touched."""
    fields_text, _ = split_frontmatter(text)
    if fields_text is None:
        return text
    newline, lines, body = _split_fields(text)
    out = []
    for line in lines:
        key = line.split(":", 1)[0].strip() if ":" in line else None
        if key == "generated" and not _GENERATED_RE.match(line):
            continue
        if (key in ("title", "description", "resource")
                and not line.split(":", 1)[1].strip()):
            continue
        out.append(line)
    return _render_fields(newline, out, body)


def body_hash(text):
    """SHA-256 of the body excluding front matter, whitespace retained.

    Any body change — including whitespace — advances the hash, so the
    finalize pass stamps exactly the pages this run touched.
    """
    _, body = split_frontmatter(text)
    return hashlib.sha256(body.encode("utf-8")).hexdigest()


def write_state(wiki, migrate=True):
    """Migrate front matter, then write the per-page body hashes + current
    generated events. This is the rolling baseline: finalize calls it again at
    the end of every run, so the next run starts from the bodies this one
    produced. Returns (migrated_count, snapshot_count)."""
    migrated = len(pass_frontmatter(wiki)) if migrate else 0
    entries = []
    for path in markdown_files(wiki):
        if path.name in RESERVED:
            continue
        text = read_text_or_none(path)
        if text is None:
            continue
        entry = {"page": path.relative_to(wiki).as_posix(),
                 "bodyHash": body_hash(text)}
        event = read_generated_event(text)
        if event:
            entry["generated"] = event
        entries.append(entry)
    entries.sort(key=lambda e: e["page"])
    try:
        with open(state_path_for(wiki), "w", encoding="utf-8") as f:
            json.dump(entries, f, indent=2)
            f.write("\n")
    except OSError as exc:
        print("openwiki-finalize: could not write state (%s)" % exc)
    return migrated, len(entries)


def read_state(state_path):
    """Load the snapshot entries, or None when the file is missing/corrupt.

    A missing state file is conservative: the caller treats every page as
    changed, matching the reference migration behavior. It self-corrects on the
    next run, which writes a fresh snapshot first.
    """
    try:
        with open(state_path, encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError):
        return None
    return data if isinstance(data, list) and all(
        isinstance(e, dict) and isinstance(e.get("page"), str) for e in data) else None


CLAIMS_DB_FILENAME = ".openwiki-claims.db"
STALE_MARKER_PREFIX = "openwiki: stale claim"
# repo://<repo-relative path>#L<start>-L<end>; the fragment and the end line
# are both optional. Anything else (an http URL, a bare path) is not evidence
# this gate can check, so it is left alone rather than guessed at.
_EVIDENCE_RE = re.compile(
    r"^repo://(?P<path>[^#]+?)(?:#L(?P<start>\d+)(?:-L(?P<end>\d+))?)?$")

_CLAIMS_SCHEMA = (
    "CREATE TABLE IF NOT EXISTS claims (page_id TEXT, id TEXT, statement TEXT, "
    "evidence TEXT, status TEXT, PRIMARY KEY (page_id, id))",
    "CREATE TABLE IF NOT EXISTS source_hashes (path TEXT PRIMARY KEY, sha TEXT)",
)


def claims_db_path(wiki):
    """Claim ledger: one sqlite file at the repo root, beside the state file,
    never inside the wiki (so no markdown-finding pass ever sees it)."""
    return wiki.resolve().parent / CLAIMS_DB_FILENAME


def page_id_for(path, wiki):
    """Ledger key for a page: relative path without .md, '/' turned into '__'."""
    return path.relative_to(wiki).with_suffix("").as_posix().replace(
        "_", "_u").replace("/", "__")


def _connect_claims(wiki, create=False):
    """Open the ledger, or None when it is absent or unusable.

    create=False never brings a database into existence: a repository that
    never adopted claims must stay byte-identical, so only claims-submit
    creates the file.
    """
    path = claims_db_path(wiki)
    if not create and not path.is_file():
        return None
    try:
        db = sqlite3.connect(path)
    except sqlite3.Error:
        return None
    try:
        for statement in _CLAIMS_SCHEMA:
            db.execute(statement)
    except sqlite3.Error:
        db.close()
        return None
    return db


def _evidence_list(raw):
    """Decode a stored/payload evidence array; anything malformed reads empty."""
    try:
        value = json.loads(raw) if isinstance(raw, str) else raw
    except ValueError:
        return []
    return value if isinstance(value, list) else []


def _id_list(value):
    """The usable ids of a payload list."""
    if not isinstance(value, list):
        return []
    return [v for v in value if isinstance(v, str) and v]


def _evidence_ref(ref):
    """(repo-relative path, start, end) for a repo:// ref, else None."""
    if not isinstance(ref, str):
        return None
    m = _EVIDENCE_RE.match(ref.strip())
    if not m:
        return None
    rel = m.group("path").strip()
    if not rel or rel.startswith("/"):
        return None
    start = int(m.group("start")) if m.group("start") else None
    end = int(m.group("end")) if m.group("end") else start
    return rel, start, end


def _source_path(root, rel):
    """Resolve an evidence path inside the repository, or None when it escapes.

    A ledger is agent-authored, so `repo://../../etc/passwd` must not become a
    read of an arbitrary file.
    """
    try:
        resolved = (root / rel).resolve()
    except (OSError, RuntimeError):
        return None
    return resolved if resolved.is_relative_to(root) else None


def _file_sha256(path):
    try:
        with open(path, "rb") as f:
            return hashlib.sha256(f.read()).hexdigest()
    except OSError:
        return None


def _line_count(path, cache):
    if path not in cache:
        try:
            with open(path, encoding="utf-8", errors="replace", newline="") as f:
                cache[path] = len(f.read().splitlines())
        except OSError:
            cache[path] = None
    return cache[path]


def refresh_source_hashes(wiki):
    """Rewrite source_hashes from every repo:// path the ledger cites.
    Returns the number of rows written; no database means nothing to do.

    A source that cannot be read gets no row: pass_claims then reports it as
    missing evidence, which is the honest answer, rather than recording a
    hash that would make the claim look verified.
    """
    db = _connect_claims(wiki)
    if db is None:
        return 0
    root = wiki.resolve().parent
    hashes = {}
    try:
        for (raw,) in db.execute("SELECT evidence FROM claims").fetchall():
            for ref in _evidence_list(raw):
                parsed = _evidence_ref(ref)
                if parsed is None or parsed[0] in hashes:
                    continue
                path = _source_path(root, parsed[0])
                if path is None:
                    continue
                sha = _file_sha256(path)
                if sha is not None:
                    hashes[parsed[0]] = sha
        db.execute("DELETE FROM source_hashes")
        db.executemany("INSERT INTO source_hashes (path, sha) VALUES (?, ?)",
                       sorted(hashes.items()))
        db.commit()
    except sqlite3.Error:
        return 0
    finally:
        db.close()
    return len(hashes)


def read_source_hashes(db):
    """The recorded evidence baseline, or {} when nothing is recorded."""
    try:
        return dict(db.execute("SELECT path, sha FROM source_hashes"))
    except sqlite3.Error:
        return {}


def _stale_marker_re(claim_id):
    return re.compile(r"^[ \t]*<!--\s*%s %s:[^\n]*?-->\r?$" % (
        re.escape(STALE_MARKER_PREFIX), re.escape(claim_id)))


def _claim_problems(evidence, root, source_hashes, line_counts):
    """(reasons, unverifiable) for one claim's evidence list.

    unverifiable counts evidence this run cannot positively check -- a non
    repo:// ref, or a source with no row in source_hashes (a claim submitted
    after the last snapshot). It gates the stale -> current restoration: a
    claim must never be "confirmed" by a run that cannot see its baseline.
    """
    reasons = []
    unverifiable = 0
    for ref in evidence:
        parsed = _evidence_ref(ref)
        if parsed is None:
            unverifiable += 1
            continue
        rel, start, end = parsed
        path = _source_path(root, rel)
        if path is None:
            reasons.append("evidence escapes repository: %s" % rel)
            continue
        if not path.is_file():
            reasons.append("evidence file not found: %s" % rel)
            continue
        if start is not None and end is not None:
            count = _line_count(path, line_counts)
            if count is None:
                reasons.append("evidence file unreadable: %s" % rel)
                continue
            if start < 1 or end < start or end > count:
                reasons.append("evidence line range out of bounds: %s#L%d-L%d "
                               "(file has %d lines)" % (rel, start, end, count))
                continue
        recorded = source_hashes.get(rel)
        if recorded is None:
            unverifiable += 1
        elif _file_sha256(path) != recorded:
            reasons.append("evidence source changed: %s" % rel)
    return reasons, unverifiable


def _sync_stale_markers(body, stale, restore, newline):
    """Add missing stale markers at the body end, drop restored ones.

    Byte-stable: a marker already present for an id is never duplicated or
    rewritten, and removing one restores the exact trailing newlines it was
    inserted before.
    """
    lines = body.split("\n")
    if restore:
        lines = _drop_marker_lines(lines, [_stale_marker_re(cid) for cid in restore])
    joined = "\n".join(lines)
    add = ["<!-- %s %s: %s -->" % (STALE_MARKER_PREFIX, cid, _comment_safe(reason))
           for cid, reason in stale
           if not any(_stale_marker_re(cid).match(line) for line in lines)]
    if not add:
        return joined
    core = joined.rstrip("\r\n")
    trailing = joined[len(core):]
    return core + newline + newline.join(add) + trailing


def pass_claims(wiki):
    """Reconcile every claim's evidence against source_hashes. Returns changed
    paths (wiki pages and the ledger). No database means no gate at all, so a
    repository that never adopted claims is byte-identical to before."""
    db = _connect_claims(wiki)
    if db is None:
        if claims_db_path(wiki).is_file():
            # 账本在但打不开：这一次没有核对任何命题，说清楚，别让它看起来像
            # "核对过、零问题"。
            print("openwiki-finalize: claims ledger unreadable (%s); claim check skipped"
                  % claims_db_path(wiki))
        return []
    root = wiki.resolve().parent
    source_hashes = read_source_hashes(db)
    line_counts = {}
    changed = []
    try:
        for path in markdown_files(wiki):
            if path.name in RESERVED:
                continue
            page_id = page_id_for(path, wiki)
            rows = db.execute(
                "SELECT id, evidence, status FROM claims WHERE page_id = ? "
                "ORDER BY id", (page_id,)).fetchall()
            if not rows:
                continue
            text = read_text_or_none(path)
            if text is None:
                continue
            fm_text, body = split_frontmatter(text)
            stale = []
            restore = []
            updates = []
            for cid, raw, status in rows:
                # The ledger key stays the raw id; only marker text and its
                # regex use the comment-safe spelling, so an id containing
                # whitespace or '-->' still updates its own row.
                safe = _comment_safe(cid)
                reasons, unverifiable = _claim_problems(
                    _evidence_list(raw), root, source_hashes, line_counts)
                if reasons:
                    if status != "stale":
                        updates.append(("stale", page_id, cid))
                    stale.append((safe, "; ".join(reasons)))
                elif not unverifiable:
                    # 标记归 gate 所有：即使 claim 已被 claims-submit 提前改回
                    # current，残留的标记也要在这里清掉，否则它会永远留在页上。
                    if status == "stale":
                        updates.append(("current", page_id, cid))
                    restore.append(safe)
            new_body = _sync_stale_markers(
                body, stale, restore, "\r\n" if "\r\n" in body else "\n")
            if new_body != body:
                updated = _rebuild(fm_text, new_body)
                if updated != text and write_text_or_skip(path, updated):
                    changed.append(str(path))
            if updates:
                db.executemany(
                    "UPDATE claims SET status = ? WHERE page_id = ? AND id = ?",
                    updates)
                db.commit()
                changed.append(str(claims_db_path(wiki)))
    except sqlite3.Error as exc:
        print("openwiki-finalize: claims pass skipped (%s)" % exc.__class__.__name__)
    finally:
        db.close()
    return changed


def _next_claim_id(db, page_id):
    """c<n>, one past the highest numeric id this page already uses."""
    highest = 0
    for (cid,) in db.execute("SELECT id FROM claims WHERE page_id = ?", (page_id,)):
        m = re.fullmatch(r"c(\d+)", cid or "")
        if m:
            highest = max(highest, int(m.group(1)))
    return "c%d" % (highest + 1)


def claims_submit(wiki, page_id, payload):
    """Sparse reconciliation of one page's claims, or None when the ledger is
    unusable. Returns counts plus the ids generated for id-less claims.

    Only what the payload names is touched: retracted ids are deleted,
    confirmed ids flip stale -> current, submitted claims are written with
    status current (a revision is the worker re-asserting it against today's
    source), and every other row survives untouched.
    """
    # 证据格式先校验，再碰账本：裸路径（src/a.py）写进去，收尾的 gate 只当
    # "不是它能检查的证据"放过，worker 的错就永远没人发现。
    for claim in payload.get("claims") or []:
        if not isinstance(claim, dict):
            continue
        for ref in _evidence_list(claim.get("evidence")):
            if not isinstance(ref, str) or not _EVIDENCE_RE.match(ref):
                raise ValueError(
                    "evidence must be repo://<path>[#L<n>-L<m>], got %r" % (ref,))
    db = _connect_claims(wiki, create=True)
    if db is None:
        return None
    summary = {"added": 0, "revised": 0, "confirmed": 0, "retracted": 0,
               "created": []}
    try:
        # One write transaction: two concurrent submits must not interleave
        # read-then-write and hand the same generated id to both.
        db.execute("BEGIN IMMEDIATE")
        for cid in _id_list(payload.get("retractedClaimIds")):
            summary["retracted"] += db.execute(
                "DELETE FROM claims WHERE page_id = ? AND id = ?",
                (page_id, cid)).rowcount
        for cid in _id_list(payload.get("confirmedClaimIds")):
            summary["confirmed"] += db.execute(
                "UPDATE claims SET status = 'current' WHERE page_id = ? "
                "AND id = ? AND status IS NOT 'current'", (page_id, cid)).rowcount
        submitted = payload.get("claims")
        submitted = submitted if isinstance(submitted, list) else []
        named = [c for c in submitted
                 if isinstance(c, dict) and isinstance(c.get("id"), str) and c.get("id")]
        unnamed = [c for c in submitted
                   if isinstance(c, dict)
                   and not (isinstance(c.get("id"), str) and c.get("id"))]
        # Explicit ids are written first so id-less claims number past them.
        for claim in named + unnamed:
            cid = claim.get("id")
            if isinstance(cid, str) and cid:
                known = db.execute(
                    "SELECT 1 FROM claims WHERE page_id = ? AND id = ?",
                    (page_id, cid)).fetchone()
                summary["revised" if known else "added"] += 1
            else:
                cid = _next_claim_id(db, page_id)
                summary["added"] += 1
                summary["created"].append(cid)
            db.execute(
                "INSERT OR REPLACE INTO claims "
                "(page_id, id, statement, evidence, status) VALUES (?, ?, ?, ?, 'current')",
                (page_id, cid, claim.get("statement") or "",
                 json.dumps(_evidence_list(claim.get("evidence")), ensure_ascii=False)))
        # 提交即断言"证据今天成立"：把刚写的引用源哈希一并记下，下一次收尾
        # 才不会立刻把它标回 stale（否则得等下一次快照，顺序又成了契约）。
        root = wiki.resolve().parent
        for claim in named + unnamed:
            for ref in _evidence_list(claim.get("evidence")):
                parsed = _evidence_ref(ref)
                path = _source_path(root, parsed[0]) if parsed else None
                sha = _file_sha256(path) if path is not None else None
                if sha is not None:
                    db.execute(
                        "INSERT OR REPLACE INTO source_hashes (path, sha) "
                        "VALUES (?, ?)", (parsed[0], sha))
        db.commit()
    except sqlite3.Error:
        try:
            db.rollback()
        except sqlite3.Error:
            pass
        db.close()
        return None
    db.close()
    return summary


def claims_submit_main(argv):
    """CLI: claims-submit <page-id> <json-file> [--wiki DIR]."""
    ap = argparse.ArgumentParser(
        prog="openwiki-finalize.py claims-submit",
        description="Sparse claim reconciliation for one wiki page.")
    ap.add_argument("page_id")
    ap.add_argument("json_file")
    ap.add_argument("--wiki", default="openwiki",
                    help="wiki directory whose parent holds .openwiki-claims.db")
    args = ap.parse_args(argv)
    try:
        with open(args.json_file, encoding="utf-8") as f:
            payload = json.load(f)
    except (OSError, ValueError) as exc:
        print("openwiki-finalize: claims-submit: cannot read payload (%s)"
              % exc.__class__.__name__)
        return 1
    if not isinstance(payload, dict):
        print("openwiki-finalize: claims-submit: payload must be a JSON object")
        return 1
    try:
        summary = claims_submit(pathlib.Path(args.wiki), args.page_id, payload)
    except ValueError as exc:
        print("openwiki-finalize: claims-submit: %s" % exc)
        return 1
    if summary is None:
        print("openwiki-finalize: claims-submit: ledger unavailable")
        return 1
    print("openwiki-finalize: claims-submit %s: %d new, %d revised, "
          "%d confirmed, %d retracted"
          % (args.page_id, summary["added"], summary["revised"],
             summary["confirmed"], summary["retracted"]))
    for cid in summary["created"]:
        print("  + %s" % cid)
    return 0


def print_issues(wiki):
    """CLI --issues: every claim that is not current, for the planner prompt."""
    rows = []
    db = _connect_claims(wiki)
    if db is not None:
        try:
            rows = db.execute(
                "SELECT page_id, id, status, evidence FROM claims "
                "WHERE status IS NOT 'current' ORDER BY page_id, id").fetchall()
        except sqlite3.Error:
            rows = []
        finally:
            db.close()
    for page_id, cid, status, raw in rows:
        print("- %s: %s (%s) -> %s" % (
            page_id, cid, status,
            ", ".join(ref for ref in _evidence_list(raw) if isinstance(ref, str))))
    if not rows:
        print("- (none)")
    return 0


def utc_now():
    """One shared run timestamp, UTC ISO 8601 with seconds, matching the
    `at` shape the reference writes (explicit UTC designator, no microseconds)."""
    return datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def pass_provenance(wiki, actor, at, state_path):
    """Stamp generated provenance per the snapshot. Runs LAST, after index
    sync and link validation, exactly like the reference `generated_provenance`
    operation. Skips reserved files and unreadable pages, never failing."""
    snapshot = read_state(state_path)
    if snapshot is None:
        # No baseline: this run was not preceded by `--snapshot`, so there is
        # no evidence about which pages changed. Stamping every page would
        # rewrite every `generated.at` with the current run's clock, which is
        # a lie about when each body last changed (and the state file is
        # deleted at the end of a run, so a second bare finalize would do it
        # again). Say so and touch no front matter at all.
        if state_path.exists():
            print("openwiki-finalize: provenance skipped — baseline unreadable "
                  "(%s); pages left unstamped. Rerun --snapshot to rebuild it."
                  % state_path)
        else:
            print("openwiki-finalize: provenance skipped — no snapshot state; "
                  "run --snapshot before finalize")
        return []
    entries = {e["page"]: e for e in snapshot}
    changed = []
    for path in markdown_files(wiki):
        if path.name in RESERVED:
            continue
        text = read_text_or_none(path)
        if text is None:
            continue
        rel = path.relative_to(wiki).as_posix()
        prior = entries.get(rel) if entries is not None else None
        body_changed = prior is None or prior.get("bodyHash") != body_hash(text)
        if body_changed:
            if split_frontmatter(text)[0] is None:
                text = ensure_frontmatter(text, path.stem.replace("-", " ").title())
            candidate = canonicalize_terminal(
                remove_field(set_generated_event(text, actor, at), "timestamp"))
        else:
            candidate = restore_generated_event(text, prior.get("generated"))
        updated = repair_frontmatter(candidate)
        if updated != text and write_text_or_skip(path, updated):
            changed.append(str(path))
    return changed


def main():
    # A subcommand, not a flag: dispatch before argparse so the optional
    # `wiki` positional cannot swallow it.
    if sys.argv[1:2] == ["claims-submit"]:
        print("openwiki-finalize: version %s" % VERSION)
        return claims_submit_main(sys.argv[2:])

    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("wiki", nargs="?", default="openwiki")
    ap.add_argument("--snapshot", action="store_true",
                    help="prepare mode: migrate front matter, then write the provenance state file")
    ap.add_argument("--actor", default="openwiki-cc",
                    help="producer recorded in `generated` events (the command passes the running model id)")
    ap.add_argument("--issues", action="store_true",
                    help="print every claim whose status is not current, then exit")
    args = ap.parse_args()

    # Before anything else, and before every early return below: the run that
    # most needs to name its version is the one that exits without doing work.
    print("openwiki-finalize: version %s" % VERSION)

    wiki = pathlib.Path(args.wiki)
    if args.issues:
        return print_issues(wiki)
    if args.snapshot and not wiki.is_dir():
        # init 的第一步：wiki 还不存在，基线就是"什么都没有"。写空快照，
        # 收尾才会把 worker 之后写出的每一页当成新增并盖戳；否则一次
        # init 运行永远拿不到任何 generated 戳。
        try:
            with open(state_path_for(wiki), "w", encoding="utf-8") as f:
                json.dump([], f, indent=2)
                f.write("\n")
        except OSError as exc:
            print("openwiki-finalize: could not write state (%s)" % exc)
            return 0
        print("openwiki-finalize: empty baseline written (%s does not exist yet)" % wiki)
        return 0
    if not wiki.is_dir():
        print("openwiki-finalize: no such directory: %s (nothing to do)" % wiki)
        return 0

    if args.snapshot:
        state_file = state_path_for(wiki)
        readable = read_state(state_file) is not None
        if readable:
            # 基线是滚动的：上一次收尾写回的哈希就是本轮起点。覆盖它会把
            # "上次运行之后的手工改动"抹掉，收尾再也看不见它们，所以这里
            # 只迁移与刷新源哈希。
            migrated = len(pass_frontmatter(wiki))
            print("openwiki-finalize: migrated %d file(s), baseline kept" % migrated)
        else:
            fm, pages = write_state(wiki)
            if state_file.exists():
                # 文件在但读不出来：留着它只会让收尾永远"没有基线"、一页都不
                # 盖章，还一路报成功。直接重建，并把这件事说出来。
                print("openwiki-finalize: baseline unreadable (%s), rebuilt: "
                      "migrated %d file(s), snapshot %d page(s)"
                      % (state_file, fm, pages))
            else:
                print("openwiki-finalize: migrated %d file(s), snapshot %d page(s)"
                      % (fm, pages))
        print("openwiki-finalize: source hashes %d" % refresh_source_hashes(wiki))
        return 0

    # Sanitize the actor: it is interpolated into front-matter lines, so a
    # newline-bearing value would inject lines. Strip it; an empty result
    # falls back to the default so the stamp always names a producer.
    actor = (args.actor or "").strip() or "openwiki-cc"

    idx = pass_indexes(wiki)
    lnk = pass_links(wiki)
    clm = pass_claims(wiki)
    mmd = pass_mermaid(wiki)
    prov = pass_provenance(wiki, actor, utc_now(), state_path_for(wiki))
    # 写回而不是删除：本轮结束时的正文哈希就是下一轮的起点。于是重复收尾
    # 幂等，快照与编辑的先后顺序也不再敏感。不再迁移 front matter —— 那是
    # Step 2 的职责，收尾不该替 worker 猜 type/title。
    write_state(wiki, migrate=False)
    for warning in report_excluded_dirs(wiki):
        print(warning)
    print("openwiki-finalize: indexes %d, links %d, provenance %d"
          % (len(idx), len(lnk), len(prov)))
    print("openwiki-finalize: claims %d, mermaid %d" % (len(clm), len(mmd)))
    for path in idx + lnk + clm + mmd + prov:
        print("  + %s" % path)
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception as exc:  # never fail a documentation run
        print("openwiki-finalize: skipped after error: %r" % exc)
        sys.exit(0)
