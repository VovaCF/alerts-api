import sys

import httpx

from app.db import get_conn, init_db

URL = "https://siren.pp.ua/api/v3/regions"
# Крим у джерела має «вічну» тривогу з 2022 року і псує статистику
EXCLUDE = {"9999"}
# Міста, які джерело віддає з типом State: id міста -> id його області
CITY_TO_OBLAST = {
    "564": "12",    # м. Запоріжжя -> Запорізька область
    "926": "17",    # м. Миколаїв -> Миколаївська область
    "1293": "22",   # м. Харків -> Харківська область
}


def is_oblast(region: dict) -> bool:
    # джерело віддає з типом State також міста й тестовий регіон,
    # тому областями вважаємо записи зі словом «область» та м. Київ
    name = region.get("regionName", "")
    return "область" in name or name == "м. Київ"


def walk(node: dict, state_id: str, out: dict) -> None:
    for ch in node.get("regionChildIds") or []:
        if isinstance(ch, dict) and ch.get("regionId"):
            out[ch["regionId"]] = state_id
            walk(ch, state_id, out)


def main() -> None:
    init_db()
    resp = httpx.get(URL, timeout=30)
    resp.raise_for_status()
    data = resp.json()
    items = data.get("states", []) if isinstance(data, dict) else data
    states = [x for x in items if x.get("regionType") == "State"]
    oblasts = [x for x in states if x["regionId"] not in EXCLUDE and is_oblast(x)]
    if not oblasts:
        sys.exit("У відповіді немає областей: перевірте формат")
    oblast_ids = {o["regionId"] for o in oblasts}

    mapping: dict[str, str] = {}
    for o in oblasts:
        walk(o, o["regionId"], mapping)
    unmapped = []
    for s in states:
        sid = s["regionId"]
        if sid in oblast_ids or sid in EXCLUDE:
            continue
        target = CITY_TO_OBLAST.get(sid)
        if target in oblast_ids:
            mapping[sid] = target
            walk(s, target, mapping)
        elif s.get("regionName", "").startswith("м. "):
            unmapped.append(s["regionName"])

    with get_conn() as conn:
        conn.execute("UPDATE regions SET is_oblast = FALSE")
        for s in oblasts:
            conn.execute(
                """INSERT INTO regions (id, name, name_en, is_oblast)
                   VALUES (%s, %s, %s, TRUE)
                   ON CONFLICT (id) DO UPDATE
                   SET name = EXCLUDED.name,
                       name_en = CASE WHEN EXCLUDED.name_en <> ''
                                      THEN EXCLUDED.name_en ELSE regions.name_en END,
                       is_oblast = TRUE""",
                (s["regionId"], s["regionName"], s.get("regionEngName", "")),
            )
        conn.execute("DELETE FROM region_map")
        with conn.cursor() as cur:
            cur.executemany(
                "INSERT INTO region_map (id, state_id) VALUES (%s, %s) "
                "ON CONFLICT (id) DO UPDATE SET state_id = EXCLUDED.state_id",
                list(mapping.items()),
            )
    print(f"Додано областей: {len(oblasts)}; зіставлено районів, громад і міст: {len(mapping)}")
    for s in oblasts:
        print(" ", s["regionId"], s["regionName"])
    if unmapped:
        print("УВАГА: міста без області (додайте в CITY_TO_OBLAST):", ", ".join(unmapped))


if __name__ == "__main__":
    main()