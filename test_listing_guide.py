import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from listing_guide import (
    cache_key,
    compiled_scenario,
    eligible_sources,
    listing_guidance,
    load_photos,
    write_cache,
)


LISTING = {
    "id": "apt-test",
    "address": "Москва, проезд Северного сада, 12, корп. 2",
    "demo": True,
}
SOURCE = {
    "id": "lift",
    "candidateListingIds": ["apt-test"],
    "address": LISTING["address"],
    "scope": "building",
    "sourceType": "resident_report",
    "sourceTitle": "Учебное сообщение жильца",
    "sourceDate": "2026-11-09",
    "sourceUrl": "/demo-sources/lift.txt",
    "demo": True,
    "sentences": ["Вечером лифт дважды останавливался."],
}
QUES = "Что известно о лифте?"


class ListingGuideTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        env = patch.dict(os.environ, {
            "LISTING_GUIDE_CACHE_FILE": str(Path(temporary.name) / "cache.json"),
            "LISTING_GUIDE_OFFLINE": "0",
        })
        env.start()
        self.addCleanup(env.stop)
        self.context, _ = compiled_scenario(LISTING, {
            "questions": [
                {"text": QUES, "sourceIds": ["lift"]},
                {"text": "Какой тип лифта установлен?", "sourceIds": []},
            ],
        }, {"lift": SOURCE})

    def answer(self, question, model, *, warm=False):
        return listing_guidance(LISTING, self.context, question, model, "test-model", warm=warm)

    def test_different_corpus_source_excluded(self):
        other_unit = {**SOURCE, "address": "Москва, проезд Северного сада, 12, корп. 1"}
        self.assertEqual(eligible_sources(LISTING, [other_unit]), {})

    def test_no_evidence_for_exact_question_or_another_house(self):
        for question in (
            "Какой тип лифта установлен?",
            "Какой марки лифт?",
            "Что с лифтом в корпусе 1?",
            "Почему останавливался лифт?",
        ):
            with self.subTest(question=question):
                model = Mock(return_value=({"sourceIds": []}, "completion-empty"))
                result = self.answer(question, model)
                self.assertEqual(result["status"], "no_data")
                self.assertEqual(result["modelStatus"], "ok")
                self.assertEqual(result["items"], [])
                _, input_data, _, _ = model.call_args.args
                self.assertEqual(input_data["sources"], [])

    def test_invalid_model_reference_never_reaches_response(self):
        model = Mock(return_value=({"sourceIds": ["other-listing"]}, "completion-invalid"))
        result = self.answer(QUES, model)
        self.assertEqual(result["modelStatus"], "source_only")
        self.assertEqual([item["sourceId"] for item in result["items"]], ["lift"])
        self.assertEqual(result["items"][0]["summary"], SOURCE["sentences"][0])
        self.assertEqual(result["items"][0]["sourceUrl"], SOURCE["sourceUrl"])

    def test_verified_cache_answers_offline_without_model(self):
        model = Mock(return_value=({"sourceIds": ["lift"]}, "completion-ok"))
        key, record = self.answer(QUES, model, warm=True)
        self.assertEqual(key, cache_key(LISTING["id"], QUES))
        write_cache({key: record})
        forbidden = Mock(side_effect=AssertionError("Offline mode called the model"))
        with patch.dict(os.environ, {"LISTING_GUIDE_OFFLINE": "1"}):
            result = self.answer(QUES, forbidden)
        forbidden.assert_not_called()
        self.assertEqual(result["modelStatus"], "cached")
        self.assertEqual(result["generatedAt"], record["generatedAt"])
        self.assertEqual(result["items"][0]["sourceId"], "lift")

    def test_changed_source_invalidates_old_cache(self):
        model = Mock(return_value=({"sourceIds": ["lift"]}, "completion-old"))
        key, record = self.answer(QUES, model, warm=True)
        write_cache({key: record})
        self.context["sources"]["lift"] = {**SOURCE, "sourceDate": "2026-11-11"}
        with patch.dict(os.environ, {"LISTING_GUIDE_OFFLINE": "1"}):
            result = self.answer(QUES, Mock(side_effect=AssertionError("Offline model called")))
        self.assertEqual(result["modelStatus"], "source_only")
        self.assertEqual(result["items"][0]["sourceDate"], "2026-11-11")
        self.assertNotEqual(result["sourcesDigest"], record["sourcesDigest"])

    def test_arbitrary_offline_question_reports_unavailable(self):
        model = Mock(side_effect=OSError("model stopped"))
        result = self.answer("Есть ли бассейн на крыше?", model)
        self.assertEqual(result["status"], "unavailable")
        self.assertEqual(result["items"], [])

    def test_gallery_only_exposes_registered_listing_asset(self):
        with tempfile.TemporaryDirectory() as folder, patch("listing_guide.ROOT", Path(folder)):
            root = Path(folder)
            image = root / "listing-photos" / "apt-test" / "photo.jpg"
            image.parent.mkdir(parents=True)
            image.touch()
            gallery = root / "listing-photos.json"
            url = "/assets/listing-photos/apt-test/photo.jpg"
            gallery.write_text(json.dumps({"apt-test": [{"url": url, "alt": "Комната"}]}))
            photos, assets = load_photos({"apt-test": LISTING})
            self.assertEqual(photos["apt-test"], [{"url": url, "alt": "Комната"}])
            self.assertEqual(assets, {url: (image.resolve(), "image/jpeg")})
            gallery.write_text(json.dumps({"apt-test": [{"url": "/assets/listing-photos/apt-test/../photo.jpg", "alt": "Комната"}]}))
            with self.assertRaises(ValueError):
                load_photos({"apt-test": LISTING})


if __name__ == "__main__":
    unittest.main()
