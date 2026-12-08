#!/bin/bash
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"

python3 - "$ROOT" <<'PY'
import re
import sys
from pathlib import Path

root = Path(sys.argv[1])
surge_dir = root / "Surge"
clash_dir = root / "Clash"

SKIP_TYPES = {"USER-AGENT", "URL-REGEX", "SUBNET"}
RENAME_TYPES = {
    "IP-ASN": "ASN",
    "DEST-PORT": "DST-PORT",
}
RE2_META = re.compile(r"([\\.+*?()|\[\]{}^$])")


def quote_re2(text):
    return RE2_META.sub(r"\\\1", text)


def wildcard_to_re2(pattern):
    parts = []
    for ch in pattern:
        if ch == "*":
            parts.append(".*")
        elif ch == "?":
            parts.append(".")
        else:
            parts.append(quote_re2(ch))
    return "".join(parts)


def convert_process_name(rest):
    # Strip Surge-only trailing options such as `,include-children`.
    value = rest.split(",", 1)[0].strip()
    if not value:
        return None
    is_path = value.startswith("/")
    has_wildcard = "*" in value or "?" in value
    if is_path:
        if value.endswith("/"):
            return f"PROCESS-PATH-REGEX,^{wildcard_to_re2(value)}"
        if has_wildcard:
            return f"PROCESS-PATH-REGEX,^{wildcard_to_re2(value)}$"
        return f"PROCESS-PATH,{value}"
    if has_wildcard:
        return f"PROCESS-NAME-REGEX,^{wildcard_to_re2(value)}$"
    return f"PROCESS-NAME,{value}"


def format_yaml_item(rule):
    if ": " in rule or rule.endswith(":") or " #" in rule or "\t" in rule:
        escaped = rule.replace("'", "''")
        return f"  - '{escaped}'"
    return f"  - {rule}"


def convert_line(line):
    stripped = line.strip()
    if not stripped or stripped.startswith(("#", ";", "//")):
        return None
    kind, comma, rest = stripped.partition(",")
    if not comma:
        return stripped
    upper_kind = kind.strip().upper()
    if upper_kind in SKIP_TYPES:
        return None
    if upper_kind == "PROCESS-NAME":
        return convert_process_name(rest)
    mapped_kind = RENAME_TYPES.get(upper_kind, upper_kind)
    return f"{mapped_kind},{rest.strip()}"


print("开始转换 Surge 规则到 Clash 格式...")
clash_dir.mkdir(exist_ok=True)
for old_yaml in clash_dir.glob("*.yaml"):
    old_yaml.unlink()

count = 0
for surge_file in sorted(surge_dir.glob("*.list")):
    name = surge_file.stem
    clash_file = clash_dir / f"{name}.yaml"
    print(f"  转换: Surge/{surge_file.name} -> Clash/{clash_file.name}")

    content = surge_file.read_bytes().decode("utf-8-sig").replace("\r\n", "\n").replace("\r", "\n")
    out_lines = ["payload:"]
    for line in content.splitlines():
        converted = convert_line(line)
        if converted is not None:
            out_lines.append(format_yaml_item(converted))

    clash_file.write_text("\n".join(out_lines) + "\n", encoding="utf-8")
    count += 1

print(f"完成！共转换 {count} 个规则文件。")
PY
