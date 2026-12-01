"""Tests that run with no API key, no photos of real clothes, and no model download."""
from types import SimpleNamespace

import numpy as np
import pandas as pd
import pytest
from PIL import Image

from closetcast import evaluate, schema, tag_claude
from closetcast.agreement import compare
from closetcast.answer_key import check_answer_key, load_answer_key
from closetcast.embed_classifier import predict_fields
from closetcast.split import assign_sets

GOOD = {
    "category": "rain jacket", "description": "yellow rain shell", "warmth": "light",
    "waterproof": "yes", "formality": "casual", "confidence": "high", "evidence": "taped seams",
}


def make_key(tmp_path, n_per_owner=30):
    rows = []
    cats = [("rain jacket", "light", "yes"), ("wool coat", "heavy", "no"), ("t-shirt", "light", "no"),
            ("puffer", "heavy", "no"), ("rain boots", "medium", "yes"), ("jeans", "medium", "no")]
    for owner in ["zane", "vy", "nhung", "peichun", "liuling"]:
        for i in range(n_per_owner):
            cat, warmth, wp = cats[i % len(cats)]
            rows.append({
                "filename": f"{owner}/IMG_{i:04d}.jpg", "owner": owner, "set": "",
                "category": cat, "warmth": warmth, "waterproof": wp, "formality": "casual",
                "clothing_type": "menswear" if owner == "zane" else "womenswear",
            })
    path = tmp_path / "answer_key.csv"
    pd.DataFrame(rows).to_csv(path, index=False)
    return path


# ---- schema ----

def test_valid_labels_pass():
    assert schema.validate(GOOD) == []


def test_bad_value_and_missing_field_are_caught():
    bad = {**GOOD, "waterproof": "maybe"}
    del bad["evidence"]
    errors = schema.validate(bad)
    assert any("waterproof" in e for e in errors)
    assert any("evidence" in e for e in errors)


def test_parse_json_inside_code_fence():
    text = 'Here you go:\n```json\n{"category": "boots"}\n```'
    assert schema.parse_json_answer(text) == {"category": "boots"}


def test_parse_json_rejects_prose():
    with pytest.raises(ValueError):
        schema.parse_json_answer("I think it is a jacket.")


def test_group_mapping():
    assert schema.group_of("Rain Jacket") == "outerwear"
    assert schema.group_of("rain boots") == "shoes"
    assert schema.group_of("cape") == "other"


# ---- claude tagger with a fake client ----

class FakeClient:
    def __init__(self, text):
        self.text = text
        self.messages = self
        self.last_request = None

    def create(self, **kwargs):
        self.last_request = kwargs
        return SimpleNamespace(
            content=[SimpleNamespace(type="thinking", thinking="..."), SimpleNamespace(type="text", text=self.text)],
            usage=SimpleNamespace(input_tokens=1500, output_tokens=120),
        )


@pytest.fixture
def photo(tmp_path):
    path = tmp_path / "jacket.jpg"
    Image.new("RGB", (3000, 2000), "navy").save(path)
    return path


def test_tag_photo_valid_answer(photo):
    import json

    client = FakeClient(json.dumps({**GOOD, "waterproof": "YES "}))
    result = tag_claude.tag_photo(photo, model="claude-haiku-5-5", client=client)
    assert result["valid"] and result["labels"]["waterproof"] == "yes"
    assert result["input_tokens"] == 1500
    assert result["cost_usd"] == pytest.approx((1500 * 0.10 + 120 * 0.50) / 1e6)
    image_block = client.last_request["messages"][0]["content"][0]
    assert image_block["source"]["media_type"] == "image/jpeg"


def test_tag_photo_invalid_answer_goes_to_manual(photo):
    result = tag_claude.tag_photo(photo, client=FakeClient("Sorry, I cannot tell."))
    assert result["valid"] is False and result["errors"]


# ---- answer key and split ----

def test_split_keeps_holdout_owner_out_of_dev(tmp_path):
    key = load_answer_key(make_key(tmp_path))
    assert check_answer_key(key) == []
    out = assign_sets(key, holdout_owner="Liuling", dev_n=50)
    assert (out["set"] == "dev").sum() == 50
    assert (out["set"] == "test").sum() == 100
    assert set(out.loc[out["owner"] == "liuling", "set"]) == {"test"}
    assert assign_sets(key, "liuling", 50)["set"].tolist() == out["set"].tolist()  # same seed, same split


def test_stratified_split_keeps_rare_items_in_proportion(tmp_path):
    key = load_answer_key(make_key(tmp_path))
    out = assign_sets(key, "liuling", dev_n=50, stratify=True)
    dev = out[out["set"] == "dev"]
    assert len(dev) == 50
    assert set(out.loc[out["owner"] == "liuling", "set"]) == {"test"}
    # The 120-photo pool is 40 waterproof, 40 heavy, 40 neither, so dev should get about 50/3 of each.
    assert abs((dev["waterproof"] == "yes").sum() - 50 / 3) <= 1
    assert abs((dev["warmth"] == "heavy").sum() - 50 / 3) <= 1
    assert assign_sets(key, "liuling", 50, stratify=True)["set"].tolist() == out["set"].tolist()


def test_answer_key_rejects_unsure_and_bad_values(tmp_path):
    path = make_key(tmp_path)
    df = pd.read_csv(path, dtype=str, keep_default_na=False)
    df.loc[0, "waterproof"] = "unsure"
    df.loc[1, "warmth"] = "toasty"
    df.to_csv(path, index=False)
    problems = check_answer_key(load_answer_key(path))
    assert len(problems) == 2


# ---- evaluation ----

def test_score_counts_and_values():
    y_true = ["yes", "yes", "yes", "no", "no"]
    y_pred = ["yes", "yes", "unsure", "yes", "no"]
    assert evaluate.score(y_true, y_pred, "yes", "recall") == (pytest.approx(2 / 3), 2, 3)
    assert evaluate.score(y_true, y_pred, "yes", "precision") == (pytest.approx(2 / 3), 2, 3)


def test_score_with_no_positives_is_nan():
    value, num, denom = evaluate.score(["no", "no"], ["no", "no"], "yes", "precision")
    assert np.isnan(value) and denom == 0


def test_bootstrap_interval_brackets_the_estimate():
    rng = np.random.default_rng(0)
    y_true = np.where(rng.random(200) < 0.4, "yes", "no")
    y_pred = np.where(rng.random(200) < 0.85, y_true, "no")
    value, _, _ = evaluate.score(y_true, y_pred, "yes", "recall")
    low, high = evaluate.bootstrap_ci(y_true, y_pred, "yes", "recall")
    assert low < value < high and 0 <= low and high <= 1


def test_majority_baseline_gets_zero_recall_on_the_rare_class(tmp_path):
    key = assign_sets(load_answer_key(make_key(tmp_path)), "liuling", 50)
    rows = key[key["set"] == "test"].reset_index(drop=True)
    baseline = evaluate.majority_predictions(key, rows)
    report = evaluate.evaluate_system("baseline", rows, baseline, holdout_owner="liuling")
    all_rows = report[report["slice"] == "all"].set_index("metric")
    assert all_rows.loc["waterproof=yes recall", "value"] == 0  # "always say no" helps no one
    assert any("liuling" in s for s in report["slice"])
    assert {"group=outerwear", "group=shoes", "type=menswear", "type=womenswear"} <= set(report["slice"])


def test_missing_predictions_count_as_misses(tmp_path):
    key = assign_sets(load_answer_key(make_key(tmp_path)), "liuling", 50)
    rows = key[key["set"] == "test"].reset_index(drop=True)
    perfect = rows[["filename"] + schema.GRADED].copy()
    half = perfect.iloc[: len(perfect) // 2]
    full = evaluate.evaluate_system("perfect", rows, perfect)
    partial = evaluate.evaluate_system("half", rows, half)
    pick = lambda r: r[(r["slice"] == "all") & (r["metric"] == "waterproof=yes recall")]["value"].iloc[0]
    assert pick(full) == 1.0 and pick(partial) < 1.0


# ---- trained classifier on embeddings ----

def test_embed_classifier_never_scores_dev_photos_it_trained_on(tmp_path):
    key = assign_sets(load_answer_key(make_key(tmp_path)), "liuling", 50).reset_index(drop=True)
    rng = np.random.default_rng(1)
    centers = {"yes": rng.normal(size=16), "no": rng.normal(size=16)}
    X = np.stack([centers[w] + 0.1 * rng.normal(size=16) for w in key["waterproof"]])
    dev = predict_fields(key, X, "dev")
    test = predict_fields(key, X, "test")
    assert len(dev) == 50 and len(test) == 100
    truth = key[key["set"] == "test"]["waterproof"].to_numpy()
    assert (test["waterproof"].to_numpy() == truth).mean() > 0.95


# ---- labeler agreement ----

def test_agreement_reports_disagreements():
    a = pd.DataFrame({"filename": ["a", "b", "c"], "category": ["boots"] * 3, "warmth": ["heavy", "light", "medium"],
                      "waterproof": ["yes", "no", "no"], "formality": ["casual"] * 3})
    b = a.copy()
    b.loc[1, "waterproof"] = "yes"
    summary, disagreements = compare(a, b)
    wp = summary.set_index("field").loc["waterproof"]
    assert wp["agree"] == "2 of 3"
    assert disagreements["filename"].tolist() == ["b"]


# ---- labeling pack ----

def test_label_pack_builds_page_and_thumbs(tmp_path):
    from closetcast.label_pack import build_pack

    photos = tmp_path / "photos"
    for owner, n in [("nhung", 3), ("liuling", 2)]:
        (photos / owner).mkdir(parents=True)
        for i in range(n):
            Image.new("RGB", (2400, 1800), "teal").save(photos / owner / f"IMG_{i}.jpg")
    out = tmp_path / "pack"
    assert build_pack(photos, out, skip_owners=["Liuling"]) == 3
    page = (out / "label.html").read_text()
    assert "__DATA__" not in page and "nhung/IMG_0.jpg" in page and "liuling" not in page
    thumb = Image.open(out / "thumbs" / "0000.jpg")
    assert max(thumb.size) == 1000
    assert '"waterproof": ["yes", "no"]' in page  # the key never offers "unsure"


def test_label_pack_refuses_nested_or_spaced_folders(tmp_path):
    from closetcast.label_pack import build_pack

    bad = tmp_path / "photos" / "drive-download" / "pei chun "
    bad.mkdir(parents=True)
    Image.new("RGB", (50, 50)).save(bad / "a.jpg")
    with pytest.raises(ValueError, match="owner folder"):
        build_pack(tmp_path / "photos", tmp_path / "pack")


def test_label_pack_files_keeps_only_listed_photos_in_order(tmp_path):
    from closetcast.label_pack import build_pack

    photos = tmp_path / "photos" / "vy"
    photos.mkdir(parents=True)
    for i in range(4):
        Image.new("RGB", (60, 60)).save(photos / f"IMG_{i}.jpg")
    out = tmp_path / "pack"
    assert build_pack(tmp_path / "photos", out, files=["vy/IMG_3.jpg", "vy/IMG_1.jpg"]) == 2
    page = (out / "label.html").read_text()
    assert page.index("vy/IMG_3.jpg") < page.index("vy/IMG_1.jpg") and "vy/IMG_0.jpg" not in page
    with pytest.raises(ValueError, match="not under"):
        build_pack(tmp_path / "photos", out, files=["vy/nope.jpg"])


# ---- wardrobe handoff ----

def test_wardrobe_flags_unsure_and_keeps_going_after_a_bad_photo():
    from closetcast.wardrobe import tag_wardrobe

    def fake_tag(photo):
        if photo == "broken.jpg":
            raise OSError("cannot read photo")
        return {"labels": {**GOOD, "waterproof": "unsure" if photo == "shell.jpg" else "yes"}, "valid": True, "errors": []}

    items = tag_wardrobe(["jacket.jpg", "shell.jpg", "broken.jpg"], tag_fn=fake_tag)
    assert [i["item_id"] for i in items] == [1, 2, 3]
    assert [i["needs_review"] for i in items] == [False, True, True]
    assert items[2]["valid"] is False and "OSError" in items[2]["errors"][0]


def test_wardrobe_failed_check_hands_over_no_labels():
    from closetcast.wardrobe import to_item

    bad = {"labels": {**GOOD, "category": "blouse"}, "valid": False, "errors": ["category: 'blouse' is not an allowed value"]}
    item = to_item(1, "blouse.jpg", bad)
    assert item["waterproof"] == "" and item["warmth"] == "" and item["needs_review"]


def test_wardrobe_example_file_matches_the_code():
    import json
    from pathlib import Path

    from closetcast.wardrobe import needs_review, to_item

    items = json.loads((Path(__file__).parent.parent / "examples" / "wardrobe_example.json").read_text())
    keys = list(to_item(1, "x.jpg", {"labels": GOOD, "valid": True, "errors": []}))
    for item in items:
        assert list(item) == keys
        assert item["needs_review"] == needs_review(item)
        if item["valid"]:
            assert schema.validate(item) == []


def test_closet_for_packing_uses_only_the_values_packing_accepts():
    from closetcast.wardrobe import packing_category, to_closet

    # Every category the tagger can return maps to one of packing.py's five.
    assert {packing_category(c) for c in schema.CATEGORIES} == {"outerwear", "top", "bottom", "shoes", "other"}
    assert packing_category("wool coat") == "outerwear" and packing_category("t-shirt") == "top"
    assert packing_category("dress") == "other"

    items = [
        {"item_id": 1, **GOOD},
        {"item_id": 2, **GOOD, "category": "sunglasses", "warmth": "n/a", "waterproof": "no"},
        {"item_id": 3, "category": "", "description": "", "warmth": "", "waterproof": ""},
    ]
    closet = to_closet(items)
    assert closet[0] == {"category": "outerwear", "type": "rain jacket", "description": "yellow rain shell",
                         "warmth": "light", "waterproof": "yes"}
    assert closet[1]["category"] == "other" and closet[1]["warmth"] == "light"
    assert closet[2]["category"] == "" and closet[2]["description"] == "item 3"


# ---- the join with Vy's weather.py and packing.py ----

def fake_weather(rain_in=0.0, low_f=50):
    return {"city": "Testville", "latitude": 0, "longitude": 0, "source": "forecast",
            "days": [{"date": "2026-12-05", "high_f": 55, "low_f": low_f, "rain_in": rain_in}]}


def test_thresholds_are_the_ones_the_packing_results_were_scored_with():
    import packing
    import weather

    assert (weather.RAIN_DAY_IN, weather.COLD_NIGHT_F, packing.FORECAST_RAIN_CUTOFF) == (0.1, 40, 0.05)


def test_every_tagger_category_is_usable_by_packing():
    from packing import clean_closet

    from closetcast.wardrobe import to_closet, to_item

    items = [to_item(n, f"{c}.jpg", {"labels": {**GOOD, "category": c, "warmth": "n/a" if c in schema.WARMTH_NA else "light"},
                                     "valid": True, "errors": []})
             for n, c in enumerate(schema.CATEGORIES, start=1)]
    kept, skipped = clean_closet(to_closet(items))
    assert len(kept) == len(schema.CATEGORIES) and skipped == []


def test_example_wardrobe_packs_for_rain_and_names_the_item_with_no_labels():
    import json
    from pathlib import Path

    from packing import build_packing_list

    from closetcast.wardrobe import to_closet

    items = json.loads((Path(__file__).parent.parent / "examples" / "wardrobe_example.json").read_text())
    result = build_packing_list(to_closet(items), fake_weather(rain_in=0.3))
    assert result["needs_rain_gear"] and result["packing_list"][0]["item"] == "Yellow hooded rain jacket with a front zip"
    assert result["alerts"] == [] and result["skipped_items"] == ["item 7"]


def test_user_fixed_packing_category_wins_over_the_tagger():
    from packing import build_packing_list

    from closetcast.wardrobe import to_closet, to_item

    bomber = to_item(1, "bomber.jpg", {"labels": {**GOOD, "category": "other", "warmth": "heavy", "waterproof": "no"},
                                        "valid": True, "errors": []})
    assert bomber["packing_category"] == "other" and bomber["needs_review"]
    cold = fake_weather(low_f=30)
    assert build_packing_list(to_closet([bomber]), cold)["alerts"][0]["type"] == "cold"
    bomber["packing_category"] = "outerwear"  # what the user picks on the confirm screen
    assert build_packing_list(to_closet([bomber]), cold)["alerts"] == []


def closet_of(*fine_categories):
    """Confirmed records in closet order, one per tagger category, the way the site sends them."""
    from closetcast.wardrobe import to_closet, to_item

    labels = [{**GOOD, "category": c, "description": c, "warmth": "light", "waterproof": "no"} for c in fine_categories]
    return to_closet([to_item(n, f"{n}.jpg", {"labels": l, "valid": True, "errors": []}) for n, l in enumerate(labels, 1)])


def test_cold_trip_packs_jeans_and_sneakers_before_shorts_and_sandals():
    from packing import build_packing_list

    # Shorts, sandals and slippers come first in the closet, so the old first-in-the-closet rule picked them.
    closet = closet_of("shorts", "jeans", "slippers", "sandals", "sneakers")
    packed = [p["item"] for p in build_packing_list(closet, fake_weather(low_f=30))["packing_list"]]
    assert packed == ["jeans", "sneakers"]
    assert "sandals" not in [p["item"] for p in build_packing_list(closet, fake_weather(rain_in=0.3))["packing_list"]]


def test_warm_dry_trip_still_packs_shorts_and_never_slippers():
    from packing import build_packing_list

    packed = [p["item"] for p in build_packing_list(closet_of("shorts", "jeans", "slippers", "sandals"), fake_weather(low_f=65))["packing_list"]]
    assert packed == ["shorts", "sandals"]


# ---- web API ----

@pytest.fixture
def api(monkeypatch):
    import json

    from fastapi.testclient import TestClient

    import weather
    from closetcast import api as api_module

    monkeypatch.setattr(api_module, "get_client", lambda: FakeClient(json.dumps(GOOD)))
    monkeypatch.setattr(weather, "get_trip_weather", lambda city, start, end: fake_weather(rain_in=0.3))
    return TestClient(api_module.app)


def test_api_tags_a_photo_sent_as_the_request_body(api, photo):
    response = api.post("/api/tag?item_id=4&name=jacket.jpg", content=photo.read_bytes())
    item = response.json()
    assert response.status_code == 200 and item["valid"]
    assert (item["item_id"], item["photo"], item["packing_category"]) == (4, "jacket.jpg", "outerwear")


def test_api_returns_a_hand_tag_record_for_a_file_that_is_not_a_photo(api):
    item = api.post("/api/tag", content=b"this is not a photo").json()
    assert item["valid"] is False and item["needs_review"] and item["warmth"] == ""
    assert api.post("/api/tag", content=b"").status_code == 400


def test_api_packs_from_confirmed_items(api):
    item = {"item_id": 1, **GOOD, "packing_category": "outerwear"}
    body = {"city": "Testville", "start": "2026-12-05", "end": "2026-12-05", "items": [item]}
    result = api.post("/api/pack", json=body).json()
    assert result["packing"]["packing_list"][0]["item"] == "yellow rain shell"
    assert result["weather"]["source"] == "forecast" and "Open-Meteo" in result["attribution"]


def test_api_errors_share_one_shape(api, monkeypatch):
    import weather

    body = {"city": "Testville", "start": "Dec 5", "end": "2026-12-05", "items": []}
    assert api.post("/api/pack", json=body).json() == {"error": "Dates must look like 2026-12-05.", "retry": False}
    assert api.post("/api/pack", json={"city": "Testville"}).status_code == 400

    def down(city, start, end):
        raise weather.WeatherUnavailable("Couldn't get weather right now. Please try again.")

    monkeypatch.setattr(weather, "get_trip_weather", down)
    body["start"] = "2026-12-05"
    response = api.post("/api/pack", json=body)
    assert response.status_code == 503 and response.json()["retry"] is True
