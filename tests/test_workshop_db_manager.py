import gzip
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from peewee import SqliteDatabase

from backend.database import models_ext
from backend.database.models_ext import WorkshopManifest, WorkshopOnlineCache, ext_db
from backend.managers.mgr_workshop_db import WorkshopDBManager


class TestWorkshopDBManager(unittest.TestCase):
    def test_read_dataset_payload_detects_gzip_by_magic_bytes(self):
        payload = {
            "version": "2026-05-18",
            "rules": [
                {
                    "oldPackageId": "legacy.mod",
                    "newPackageId": "replacement.mod",
                }
            ],
        }

        with tempfile.TemporaryDirectory() as temp_dir:
            misleading_path = Path(temp_dir) / "replacements.json"
            misleading_path.write_bytes(
                gzip.compress(json.dumps(payload, ensure_ascii=False).encode("utf-8"))
            )

            manager = object.__new__(WorkshopDBManager)
            loaded = manager._read_dataset_payload(misleading_path)

        self.assertEqual(loaded, payload)

    def test_require_dataset_field_rejects_missing_required_payload_field(self):
        manager = object.__new__(WorkshopDBManager)

        with self.assertRaises(ValueError) as ctx:
            manager._require_dataset_field({"version": "2026-05-18"}, "database", dict, "SteamDB")

        self.assertIn("database", str(ctx.exception))

    def _prepare_rows(self, records):
        with tempfile.TemporaryDirectory() as temp_dir:
            path = Path(temp_dir) / "steamDB.json"
            path.write_text(json.dumps({"version": 1, "database": records}, ensure_ascii=False), encoding="utf-8")
            manager = object.__new__(WorkshopDBManager)
            return {row["workshop_id"]: row for row in manager.prepare_dataset("workshop_db", path)["rows"]}

    def test_prepare_workshop_db_keeps_title_tags_and_versions_without_package_id(self):
        rows = self._prepare_rows({
            "1000000001": {
                "steamName": "Alpha 汉化",
                "tags": [{"tag": "1.6", "display_name": "1.6"}, {"tag": "Translation", "display_name": "Translation"}],
                "dependencies": {"1000000002": ["Alpha", "https://example.invalid"]},
            },
            "1000000002": {
                "steamName": "[1.6] Alpha", "name": "Alpha", "packageId": "Alpha.Mod",
                "gameVersions": ["1.5"], "tags": [{"tag": "1.6"}], "unpublished": True,
            },
            "1000000003": {"steamName": None, "tags": None},
        })

        pack = rows["1000000001"]
        self.assertIsNone(pack["package_id"])
        self.assertEqual(pack["name"], "Alpha 汉化")
        self.assertEqual(pack["game_versions"], ["1.6"])
        self.assertEqual(pack["tags"], ["1.6", "Translation"])
        self.assertFalse(pack["unpublished"])
        # 上游已提供 About.xml 数据时，不能被工坊标题或标签覆盖。
        self.assertEqual(rows["1000000002"]["name"], "Alpha")
        self.assertEqual(rows["1000000002"]["game_versions"], ["1.5"])
        self.assertTrue(rows["1000000002"]["unpublished"])
        self.assertEqual((rows["1000000003"]["name"], rows["1000000003"]["tags"]), ("", []))

    def test_manifest_schema_change_keeps_online_cache(self):
        with tempfile.TemporaryDirectory() as temp_dir, patch.object(models_ext, "DATA_DIR", temp_dir):
            old_db = SqliteDatabase(str(Path(temp_dir) / "workshop_cache.db"))
            with old_db.bind_ctx(models_ext.EXT_MODELS):
                old_db.create_tables(models_ext.EXT_MODELS)
                WorkshopOnlineCache.create(workshop_id="1000000001", translations={"zh-CN": {"title": "译名"}})
            old_db.execute_sql("ALTER TABLE workshopmanifest DROP COLUMN tags")
            old_db.close()
            try:
                self.assertTrue(models_ext.init_ext_db())
                self.assertTrue(models_ext.validate_ext_schema(ext_db, [WorkshopManifest]))
                cached = WorkshopOnlineCache.get_by_id("1000000001")
                self.assertEqual(cached.translations["zh-CN"]["title"], "译名")
            finally:
                ext_db.close()


if __name__ == "__main__":
    unittest.main()
