import csv, json
from pathlib import Path
from .models import CatalogueItem, RateEvent, dec

def read_json(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)

def load_rates(path):
    raw = read_json(path)
    events = []
    for row in raw:
        events.append(RateEvent(
            metal=str(row["metal"]).upper(),
            purity=str(row["purity"]).upper(),
            rate_per_gram=dec(row["rate_per_gram"], "rate_per_gram"),
            effective_at=str(row["effective_at"]),
        ))
    return events

def load_catalogue(path):
    items = {}
    with open(path, newline="", encoding="utf-8-sig") as f:
        for row in csv.DictReader(f):
            item = CatalogueItem(
                tag_id=row["tag_id"].strip(),
                metal=row["metal"].strip().upper(),
                purity=row["purity"].strip().upper(),
                gross_weight=dec(row["gross_weight"], "gross_weight"),
                stone_weight=dec(row["stone_weight"], "stone_weight"),
                making_type=row["making_type"].strip().upper(),
                making_value=dec(row["making_value"], "making_value"),
                wastage_percent=dec(row["wastage_percent"], "wastage_percent"),
                stone_value=dec(row["stone_value"], "stone_value"),
                huid=row.get("huid", "").strip().upper(),
                handcrafted=row.get("handcrafted", "false").strip().lower() in ("true", "1", "yes"),
            )
            if item.tag_id in items:
                raise ValueError(f"Duplicate catalogue tag_id: {item.tag_id}")
            items[item.tag_id] = item
    return items
