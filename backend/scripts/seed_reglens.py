"""RegLens에서 전세대출 관련 법령·행정규칙 본문을 수집해 기존 Chroma 색인에 추가한다."""
import sys
from pathlib import Path

from dotenv import load_dotenv

BACKEND_DIR = Path(__file__).resolve().parents[1]
REGLENS_DIR = BACKEND_DIR.parents[1] / "RegLens"
ITEM_IDS = ("law:013704", "law:014044", "adm:77048", "adm:21829", "law:009591", "law:009656")


def seed() -> int:
    if not (REGLENS_DIR / "collector.py").is_file():
        print("JeonsePlanner와 같은 상위 폴더에 RegLens를 두세요.")
        return 1

    load_dotenv(BACKEND_DIR / ".env")
    sys.path.insert(0, str(REGLENS_DIR))
    from collector import Collector
    from config import get_settings
    from data_prep.items import load_items
    from indexing import SOURCE_LAW
    from llm import get_embeddings
    from store import count, open_stores

    settings = get_settings()
    if not (settings.chroma_dir / "chroma.sqlite3").is_file():
        print("먼저 RegLens의 scripts/index_meta.py로 메타데이터를 색인하세요.")
        return 1

    items = {item.item_id: item for item in load_items(settings.items_file)}
    missing = [item_id for item_id in ITEM_IDS if item_id not in items]
    if missing:
        print("RegLens 항목 파일에서 찾을 수 없는 ID: " + ", ".join(missing))
        return 1

    seed_dir = settings.chroma_dir / "seed"
    settings = settings.with_overrides(data_dir=seed_dir, collect_cache=seed_dir / "collect_cache.json")
    stores = open_stores(get_embeddings(), settings)
    if count(stores.meta) == 0:
        print("먼저 RegLens의 scripts/index_meta.py로 메타데이터를 색인하세요.")
        return 1

    collector = Collector(stores, llm=None, settings=settings)
    failed = False
    for item_id in ITEM_IDS:
        item = items[item_id]
        try:
            result = collector.collect_self_only(item)
            current = stores.docs.get(where={"$and": [
                {"item_id": {"$eq": item_id}},
                {"source_type": {"$eq": SOURCE_LAW}},
                {"is_self_body": {"$eq": True}},
                {"historical": {"$eq": False}},
                {"version_ef": {"$eq": item.effective}},
            ]}, include=[])
            chunks = len(current["ids"])
        except Exception as exc:
            print(f"{item_id} {item.name}: 색인 실패 ({type(exc).__name__})")
            failed = True
            continue
        print(f"{item_id} {item.name}: 현행 본문 {chunks}개, 이번에 추가한 전체 청크 {result.indexed_chunks}개")
        for warning in result.warnings:
            print(f"  {warning}")
        failed |= chunks == 0
    return int(failed)


def main() -> int:
    try:
        return seed()
    except Exception as exc:
        print(f"RegLens 색인 준비 실패 ({type(exc).__name__})")
        return 1


if __name__ == "__main__":
    sys.exit(main())
