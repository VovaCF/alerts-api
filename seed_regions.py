import sys

import httpx

from app.db import get_conn, init_db

URL = "https://siren.pp.ua/api/v3/regions"
# Крим у джерела має «вічну» тривогу з 2022 року і псує статистику
EXCLUDE = {"9999"}


def is_oblast(region: dict) -> bool:
    # джерело віддає з типом State також міста й тестовий регіон,
    # тому областями вважаємо записи зі словом «область» та м. Київ
    name = region.get("regionName", "")
    return "область" in name or name == "м. Київ"


def main() -> None:
    init_db()
    resp = httpx.get(URL, timeout=15)
    resp.raise_for_status()
    data = resp.json()
    items = data.get("states", []) if isinstance(data, dict) else data
    states = [
        x for x in items
        if x.get("regionType") == "State"
        and x.get("regionId") not in EXCLUDE
        and is_oblast(x)
    ]
    if not states:
        sys.exit("У відповіді немає областей: перевірте формат")

    with get_conn() as conn:
        conn.execute("UPDATE regions SET is_oblast = FALSE")
        for s in states:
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
    print(f"Додано областей: {len(states)}")
    for s in states:
        print(" ", s["regionId"], s["regionName"])


if __name__ == "__main__":
    main()