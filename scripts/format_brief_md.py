from pathlib import Path
import json

brief_files = sorted(Path("outputs").glob("**/daily_brief.json"))
if not brief_files:
    raise SystemExit("daily_brief.json not found")

data = json.loads(brief_files[0].read_text(encoding="utf-8"))
plan = data.get("production_plan", [])
captions = data.get("caption_pack", [])

lines = [
    f"# {data.get('series_title', 'The Loop Room')} — Daily Production Brief ({data.get('date', '')})",
    "",
    "## Videos (4)",
]
for item in [x for x in plan if x.get("type") == "video"]:
    lines.append(f"- [ ] **Slot {item['slot']} ({item['publish_window']} TR)** | `{item['angle']}`")
    lines.append(f"  - **Topic:** {item['topic']}")
    lines.append(f"  - **Hook:** {item['hook']}")

lines += ["", "## Carousels (2)"]
for item in [x for x in plan if x.get("type") == "carousel"]:
    lines.append(f"- [ ] **Slot {item['slot']} ({item['publish_window']} TR)** | {item.get('slides', 6)} slides | `{item['angle']}`")
    lines.append(f"  - **Topic:** {item['topic']}")
    lines.append(f"  - **Hook:** {item['hook']}")

lines += ["", "## Stories (10)"]
for item in [x for x in plan if x.get("type") == "story"]:
    lines.append(f"- [ ] **{item['publish_window']} TR** — {item['hook']}")

lines += ["", "## Caption & CTA Pack (First 6)"]
for idx, cap in enumerate(captions[:6], 1):
    tags = " ".join(cap.get("hashtags", []))
    text = cap.get("caption", "").replace("\n", " / ")
    lines.append(f"{idx}. **{cap.get('type', '').upper()}:** {text} `{tags}`")

Path("daily_brief_issue.md").write_text("\n".join(lines), encoding="utf-8")
