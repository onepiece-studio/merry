"""Regenerate metadata headers for the rule sets in Surge/."""

import argparse
import re
import subprocess
import sys
from collections import Counter
from datetime import datetime, timedelta, timezone
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
RULE_TYPES = ("DOMAIN", "DOMAIN-SUFFIX", "DOMAIN-KEYWORD", "USER-AGENT", "IP-CIDR", "IP-CIDR6")
SINGAPORE = timezone(timedelta(hours=8))
RULE_PATTERN = r"^[[:space:]]*[A-Za-z][A-Za-z0-9-]*[[:space:]]*,"
GENERATED_HEADER = re.compile(
    r"\A# NAME: [^\n]*\n# AUTHOR: [^\n]*\n# UPDATED: [^\n]*\n"
    r"(?:# [A-Z][A-Z0-9-]*: [0-9]+\n)*?# TOTAL: [0-9]+(?:\n|$)"
)
LEGACY_META_LINE = re.compile(
    r"^# (?:(?:NAME|AUTHOR|UPDATED):|(?:TOTAL|[A-Z][A-Z0-9-]*):[ \t]*[0-9]+[ \t]*$)"
)
NAME_LINE = re.compile(r"^# NAME:[ \t]*(\S.*)$", re.MULTILINE)


def git(*args):
    return subprocess.check_output(["git", *args], cwd=ROOT, text=True).strip()


def ensure_full_history():
    if git("rev-parse", "--is-shallow-repository") == "true":
        raise RuntimeError(
            "Cannot compute UPDATED timestamps in a shallow clone; "
            "run `git fetch --unshallow` first."
        )


def decode_text(raw):
    return raw.decode("utf-8-sig").replace("\r\n", "\n").replace("\r", "\n")


def parse_rules(content, label):
    lines = content.splitlines(keepends=True)
    counts = Counter()
    first_rule = len(lines)
    for index, line in enumerate(lines):
        stripped = line.strip()
        if not stripped or stripped.startswith(("#", ";", "//")):
            continue
        kind, comma, _ = stripped.partition(",")
        if not comma or not re.fullmatch(r"[A-Za-z][A-Za-z0-9-]*", kind.strip()):
            raise ValueError(f"{label}:{index + 1}: invalid rule: {stripped}")
        if not counts:
            first_rule = index
        counts[kind.strip().upper()] += 1
    return lines, first_rule, counts


def update_time(path):
    relative = path.relative_to(ROOT).as_posix()
    # Ignore commits that only regenerate headers or edit comments.
    # Follow renames and copies for legacy URLs.
    epoch = git(
        "log", "-1", "--format=%ct", "--follow", "-C", "--find-copies-harder",
        "-G", RULE_PATTERN, "--", relative,
    )
    if not epoch:
        # For a tracked file that has never contained rules, use its creation commit
        # so header-formatting commits do not advance UPDATED.
        history = git("log", "--format=%ct", "--follow", "--", relative).splitlines()
        if history:
            epoch = history[-1]
    if epoch:
        return int(epoch)
    return path.stat().st_mtime


def render_file(path):
    original = path.read_bytes()
    content = decode_text(original)
    lines, first_rule, counts = parse_rules(content, path.name)

    preamble = "".join(lines[:first_rule])
    match = GENERATED_HEADER.match(preamble)
    if match:
        name_source = match.group(0)
        remaining_preamble = preamble[match.end():]
    else:
        name_source = preamble
        remaining_preamble = "".join(
            line for line in preamble.splitlines(keepends=True)
            if not LEGACY_META_LINE.match(line.rstrip("\n"))
        )

    name = path.stem
    old_name = NAME_LINE.search(name_source)
    if old_name:
        name = old_name.group(1).strip()

    rest = (remaining_preamble + "".join(lines[first_rule:])).lstrip("\n")
    updated = datetime.fromtimestamp(update_time(path), SINGAPORE)
    header = [
        f"# NAME: {name}",
        "# AUTHOR: OnePiece Studio",
        f"# UPDATED: {updated:%Y-%m-%d %H:%M:%S}",
    ]
    for kind in (*RULE_TYPES, *sorted(counts.keys() - RULE_TYPES)):
        if kind in counts:
            header.append(f"# {kind}: {counts[kind]}")
    header.append(f"# TOTAL: {sum(counts.values())}")

    result = "\n".join(header) + ("\n\n" + rest if rest else "\n")
    encoded = result.encode("utf-8")
    return None if encoded == original else encoded


def sync_body(src_path, dst_path):
    upstream_content = decode_text(src_path.read_bytes())
    _, _, counts = parse_rules(upstream_content, src_path.name)
    if not counts:
        raise ValueError(f"{src_path.name}: upstream file contains no rules")
    upstream_body = upstream_content.lstrip("\n")

    existing_header = ""
    existing_original = None
    if dst_path.exists():
        existing_original = dst_path.read_bytes()
        existing_content = decode_text(existing_original)
        match = GENERATED_HEADER.match(existing_content)
        if match:
            existing_header = match.group(0).rstrip("\n")
            existing_body = existing_content[match.end():].lstrip("\n")
        else:
            existing_body = existing_content.lstrip("\n")
        if existing_body == upstream_body:
            return False

    result = f"{existing_header}\n\n{upstream_body}" if existing_header else upstream_body
    encoded = result.encode("utf-8")
    if encoded != existing_original:
        dst_path.write_bytes(encoded)
        display = dst_path.relative_to(ROOT) if dst_path.is_relative_to(ROOT) else dst_path
        print(display)
        return True
    return False


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    group = parser.add_mutually_exclusive_group()
    group.add_argument(
        "--check",
        action="store_true",
        help="validate rules and exit non-zero if any header needs updating",
    )
    group.add_argument(
        "--sync-body",
        nargs=2,
        metavar=("SRC", "DST"),
        help="validate upstream SRC and update DST body while preserving its generated header",
    )
    args = parser.parse_args()

    if args.sync_body:
        src, dst = (Path(p).resolve() for p in args.sync_body)
        sync_body(src, dst)
        return

    ensure_full_history()
    updates = []
    for rule_file in sorted((ROOT / "Surge").glob("*.list")):
        encoded = render_file(rule_file)
        if encoded is not None:
            updates.append((rule_file, encoded))

    if args.check:
        for rule_file, _ in updates:
            print(rule_file.relative_to(ROOT))
        if updates:
            sys.exit(1)
        return

    for rule_file, encoded in updates:
        rule_file.write_bytes(encoded)
        print(rule_file.relative_to(ROOT))


if __name__ == "__main__":
    main()
