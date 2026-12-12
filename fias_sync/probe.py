from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from .matching import house_key_from_text
from .providers.base import ProviderError
from .providers.fias import FiasProvider, extract_items, to_item
from .providers.http import HttpClient, enable_system_certificates


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="fias_sync.probe",
        description="Проверка доступа к API ФИАС на конкретном адресе",
    )
    parser.add_argument("address", help='например: "Пермский край, г Пермь, ул Ленина, д 1"')
    parser.add_argument("--address-type", type=int, choices=(1, 2), default=2)
    parser.add_argument("--ca-bundle")
    parser.add_argument("--fias-token")
    parser.add_argument("--debug-log", default="fias_probe.log")
    args = parser.parse_args(argv)

    enable_system_certificates()
    http = HttpClient(ca_bundle=args.ca_bundle, debug_log=Path(args.debug_log))
    provider = FiasProvider(http, address_type=args.address_type, token=args.fias_token)

    try:
        print("1. Токен...")
        token = provider._load_token()
        print(f"   получен, длина {len(token)}")

        print(f"2. GetAddressHint: {args.address}")
        hints = provider._hints(args.address)
        print(f"   найдено: {len(hints)}")
        for item in hints[:5]:
            print(f"   - {item.full_name} | level={item.level} | id={item.object_id} | path={item.path}")
        if not hints:
            print("   пусто, смотрите сырой ответ в", args.debug_log)
            return 1

        house = next(
            (h for h in hints if not house_key_from_text(h.full_name).is_empty()),
            hints[0],
        )
        house = provider._complete(house)
        info = provider._house_info(house)
        print(f"3. Дом: {info.full_name}")
        print(f"   GUID={info.guid} object_id={info.object_id} path={info.path}")
        print(f"   индекс={info.postal_code or '-'} ОКТМО={info.oktmo or '-'}")

        print("4. Помещения дома (GetAddressItems, уровень 11)...")
        items = provider._children(info.path, 11)
        print(f"   получено: {len(items)}")
        for item in items[:5]:
            postal = item.details.get("postal_code", "-")
            print(f"   - {item.type_name} {item.number} | {item.guid} | индекс {postal}")
        if items:
            print("   пример разобранного элемента:")
            print("   " + json.dumps(vars(items[0]), ensure_ascii=False))

        print("5. GetAddressItemByGuid (поиск дома по GUID)...")
        by_guid = provider._call(
            "GET",
            "GetAddressItemByGuid",
            params={"object_guid": info.guid, "address_type": args.address_type},
        )
        found = [to_item(d) for d in extract_items(by_guid)]
        print(f"   найдено: {len(found)}")
        for item in found[:2]:
            print(f"   - {item.full_name} | id={item.object_id} | path={item.path}")
    except ProviderError as exc:
        print(f"Ошибка: {exc}")
        print(f"Сырые запросы и ответы: {args.debug_log}")
        return 1
    print(f"Сырые запросы и ответы: {args.debug_log}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
