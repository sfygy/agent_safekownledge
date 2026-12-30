"""Display mapped positions without falling back to internal locator keys."""

from pathlib import Path


def display_fields(item):
    if not item.get("has_v4_map"):
        return {"locator": item.get("locator", ""), "title_name": item.get("title_name") or ""}
    name = item["doc_name"].strip()
    headings = [s.strip() for s in item.get("heading_path") or [] if s.strip()]
    if headings and headings[0] in {name, Path(name).stem}:
        headings.pop(0)
    locator = (item.get("raw_locator") or "").strip()
    page = item.get("page_no")
    fields = dict(has_v4_map=True, raw_locator=locator, locator=locator,
                  heading_path=headings, title_name=" / ".join(headings))
    if type(page) is int and page > 0:
        fields["page_no"] = page
    return fields


def position(item):
    fields = display_fields(item)
    if not fields.get("has_v4_map"):
        return fields["locator"]
    parts = fields["heading_path"].copy()
    if fields["locator"] and fields["locator"] not in parts:
        parts.append(fields["locator"])
    if "page_no" in fields:
        parts.append(f"第{fields['page_no']}页")
    return " · ".join(parts)
