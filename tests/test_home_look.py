"""Colours, patterns, walls and floors: what she (or the owner in the panel) changes shows at home."""

import sys
import tempfile
import unittest
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))

import panel_server  # noqa: E402

from astrbot_plugin_simlife_world.core import home_change, home_decor, home_finish, view_state  # noqa: E402

NOW = datetime(2026, 12, 18, 20, 0)
P = "p"


class Words(unittest.TestCase):
    def test_a_colour_and_a_pattern_are_read_from_her_words(self):
        look = home_finish.describe("浅蓝色条纹的")
        self.assertEqual((look["color"], look["pattern"]), (home_finish.COLORS["浅蓝"], "stripes"))
        self.assertEqual(home_finish.describe("奶白色")["color_name"], "奶白色")
        self.assertEqual(home_finish.describe("墨绿格子")["pattern"], "plaid")
        self.assertEqual(home_finish.color_of("换成咖啡色的")[0], home_finish.COLORS["咖啡"])
        dark, light = home_finish.color_of("深绿的")[0], home_finish.color_of("浅绿色")[0]
        self.assertNotEqual(dark, light)
        self.assertRegex(dark, r"^#[0-9a-f]{6}$")

    def test_things_that_only_sound_like_colours_are_not(self):
        for text in ("新买的那套", "咖啡机旁边", "白天再说", "红烧肉", "原木风", "金鱼", "薄荷糖", "青菜"):
            with self.subTest(text):
                self.assertEqual(home_finish.color_of(text), ("", ""))
                self.assertFalse(home_finish.visible(home_finish.describe(text)))

    def test_a_floor_also_says_what_it_is_made_of(self):
        look = home_finish.describe("深棕色木地板", floor=True)
        self.assertEqual((look["kind"], look["color"]), ("wood", home_finish.COLORS["深棕"]))
        self.assertEqual(home_finish.describe("浅灰色瓷砖", floor=True)["kind"], "tile")
        self.assertNotIn("kind", home_finish.describe("木地板"))


class House(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.data = Path(self._tmp.name)
        self.plans = self.data / "plans.json"
        self.base, _ = view_state.load_home_items(self.plans, P, apply_overrides=False)

    def tearDown(self):
        self._tmp.cleanup()

    def change(self, target, content="", action="换内容", **more):
        more.setdefault("now", NOW)
        return home_change.apply(self.data, P, self.base, target=target, action=action, content=content, **more)

    def item(self, item_id, now=NOW):
        items, _ = view_state.load_home_items(self.plans, P, now=now)
        return next(item for item in items if item["id"] == item_id)

    def test_new_sheets_colour_the_bed(self):
        result = self.change("床单", "浅蓝色条纹")
        self.assertTrue(result["ok"], result)
        self.assertIn("家里看得到", result["message"])
        bed = self.item("bed")
        self.assertEqual(bed["finish"]["color"], home_finish.COLORS["浅蓝"])
        self.assertEqual(bed["finish"]["pattern"], "stripes")
        self.assertEqual(bed["look_note"], "浅蓝色条纹的床单")
        self.assertEqual(bed["name"], "床")  # still the bed
        self.assertIn("卧室的床：浅蓝色条纹的床单（12-18 改的）", home_decor.changes(self.base, self.data, P, NOW))

    def test_words_without_a_colour_stay_a_note(self):
        result = self.change("客厅的沙发", "新买的那套灯芯绒")
        self.assertTrue(result["ok"])
        self.assertNotIn("家里看得到", result["message"])
        sofa = self.item("sofa")
        self.assertNotIn("finish", sofa)
        self.assertEqual(sofa["look_note"], "新买的那套灯芯绒")

    def test_a_wall_is_repainted(self):
        result = self.change("卧室的墙", "薄荷绿色")
        self.assertTrue(result["ok"], result)
        looks = home_decor.surfaces(self.data, P, NOW)
        self.assertEqual(looks["卧室"]["wall"]["color"], home_finish.COLORS["薄荷绿"])
        self.assertIn("卧室的墙面：薄荷绿色（12-18 改的）", home_decor.changes(self.base, self.data, P, NOW))
        self.assertFalse(self.change("卧室的墙", action="收起")["ok"])
        self.assertTrue(self.change("卧室的墙", action="恢复原样")["ok"])
        self.assertEqual(home_decor.surfaces(self.data, P, NOW), {})
        self.assertFalse(self.change("卧室的墙", action="恢复原样")["ok"])

    def test_the_room_she_is_in_settles_which_wall(self):
        asked = self.change("墙", "奶白色")
        self.assertFalse(asked["ok"])
        self.assertIn("哪个房间", asked["message"])
        self.assertTrue(self.change("墙", "奶白色", here="书房")["ok"])
        self.assertIn("书房", home_decor.surfaces(self.data, P, NOW))

    def test_floor_rug_and_curtain(self):
        self.assertTrue(self.change("客厅地板", "浅灰色瓷砖")["ok"])
        self.assertTrue(self.change("客厅的地毯", "砖红色")["ok"])
        self.assertTrue(self.change("客厅的窗帘", "雾蓝色")["ok"])
        looks = home_decor.surfaces(self.data, P, NOW)["客厅"]
        self.assertEqual(looks["floor"]["kind"], "tile")
        self.assertEqual(looks["rug"]["color"], home_finish.COLORS["砖红"])
        self.assertEqual(looks["curtain"]["color"], home_finish.COLORS["雾蓝"])

    def test_a_rug_that_is_a_piece_stays_a_piece(self):
        result = self.change("衣帽间的地毯", "鹅黄色")
        self.assertTrue(result["ok"], result)
        self.assertEqual(result["item_id"], "round_rug")
        self.assertEqual(home_decor.surfaces(self.data, P, NOW), {})
        self.assertEqual(self.item("round_rug")["finish"]["color"], home_finish.COLORS["鹅黄"])

    def test_the_photo_wall_is_still_a_picture(self):
        result = self.change("客厅的照片墙", "我们去海边的照片")
        self.assertTrue(result["picture"])
        self.assertEqual(home_decor.surfaces(self.data, P, NOW), {})

    def test_away_from_home_the_wall_waits(self):
        back = datetime(2026, 12, 18, 21, 30)
        result = self.change("卧室的墙", "奶白色", back_home_at=back)
        self.assertTrue(result["pending"])
        self.assertIn("21:30", result["message"])
        self.assertEqual(home_decor.surfaces(self.data, P, NOW), {})
        self.assertIn("卧室", home_decor.surfaces(self.data, P, datetime(2026, 12, 18, 21, 31)))
        self.assertTrue(any("到家就改" in line for line in home_decor.changes(self.base, self.data, P, NOW)))

    def test_changes_are_logged_newest_first(self):
        self.change("床单", "浅蓝色条纹")
        self.change("卧室的墙", "奶白色", by="主人", now=datetime(2026, 12, 18, 20, 5))
        self.change("没有的东西", "红色")  # nothing changed, nothing logged
        log = home_decor.history(self.data, P)
        self.assertEqual([entry["text"] for entry in log], ["卧室的墙面改成了「奶白色」", "卧室的床改成了「浅蓝色条纹的床单」"])
        self.assertEqual(log[0]["by"], "主人")
        self.assertIn("卧室的墙面：奶白色（12-18 主人在面板里改的）", home_decor.changes(self.base, self.data, P, NOW))
        for index in range(home_decor.LOG_LIMIT + 5):
            home_decor.log_change(self.data, P, f"第{index}次", now=NOW)
        self.assertEqual(len(home_decor.history(self.data, P, limit=999)), home_decor.LOG_LIMIT)

    def test_her_own_words_recolour_too(self):
        self.assertEqual(home_change.said_swap("刚把床单换成了浅蓝色的，看着清爽多了"), ("床单", "浅蓝色的"))
        self.assertEqual(home_change.said_swap("卧室的墙刷成了奶白色"), ("卧室的墙", "奶白色"))
        for words in ("把床单换成了新买的那套", "要不把床单换成浅蓝色的", "床单换成浅蓝色了吗", "回去就把墙刷成奶白色"):
            with self.subTest(words):
                self.assertIsNone(home_change.said_swap(words))
        done = home_change.follow_words(self.data, P, self.base, "刚把床单换成了浅蓝色的，看着清爽多了", now=NOW)
        self.assertTrue(done and done["ok"])
        self.assertEqual(self.item("bed")["finish"]["color"], home_finish.COLORS["浅蓝"])
        # saying it again changes nothing
        self.assertIsNone(home_change.follow_words(self.data, P, self.base, "床单换成了浅蓝色的", now=NOW))
        self.assertIsNone(home_change.follow_words(self.data, P, self.base, "墙刷成了奶白色", now=NOW))  # which room?
        self.assertTrue(home_change.follow_words(self.data, P, self.base, "墙刷成了奶白色", here="卧室", now=NOW)["ok"])


class Panel(unittest.TestCase):
    """The owner changes looks from the decor drawer."""

    @classmethod
    def setUpClass(cls):
        cls._tmp = tempfile.TemporaryDirectory()
        cls.data_dir = Path(cls._tmp.name)
        cls.api = panel_server.make_api(cls.data_dir)

    @classmethod
    def tearDownClass(cls):
        cls._tmp.cleanup()

    def post(self, endpoint, **payload):
        return self.api.dispatch(endpoint, "POST", {}, {"persona": panel_server.PERSONA, **payload})

    def get(self, endpoint):
        return self.api.dispatch(endpoint, "GET", {"persona": panel_server.PERSONA}, {})

    def test_the_owner_changes_looks_in_the_panel(self):
        done = self.post("decor/look", item_id="moon_art", content="海边日落")
        self.assertTrue(done["ok"], done)
        self.assertEqual(done["message"], "卧室的月亮挂画换成了「海边日落」")
        self.assertEqual(done["_draw"]["item_id"], "moon_art")
        self.assertTrue(self.post("decor/look", item_id="sofa", content="墨绿色格子")["ok"])
        self.assertTrue(self.post("decor/look", room="卧室", part="wall", content="奶白色")["ok"])
        home = self.get("home_items")
        by_id = {item["id"]: item for item in home["items"]}
        self.assertEqual(by_id["moon_art"]["art"]["motif"], "sun")
        self.assertEqual(by_id["sofa"]["finish"]["pattern"], "plaid")
        self.assertEqual(home["surfaces"]["卧室"]["wall"]["color_name"], "奶白色")
        self.assertEqual(home["changes"][0]["by"], "主人")
        decor = self.get("decor/items")
        self.assertEqual(next(item for item in decor["items"] if item["id"] == "sofa")["look"], "墨绿色格子")
        self.assertTrue(next(item for item in decor["items"] if item["id"] == "moon_art")["is_picture"])
        wall = next(entry for entry in decor["surfaces"] if (entry["room"], entry["part"]) == ("卧室", "wall"))
        self.assertEqual(wall["look"], "奶白色")
        # back to how it was
        self.assertTrue(self.post("decor/look", item_id="sofa", reset=True)["ok"])
        self.assertTrue(self.post("decor/look", room="卧室", part="wall", reset=True)["ok"])
        home = self.get("home_items")
        self.assertNotIn("finish", next(item for item in home["items"] if item["id"] == "sofa"))
        self.assertEqual(home["surfaces"], {})

    def test_bad_requests_change_nothing(self):
        self.assertEqual(self.post("decor/look", item_id="ghost", content="红色")["error"], "没有这件家具")
        self.assertEqual(self.post("decor/look", item_id="sofa")["error"], "先写上要换成什么")
        self.assertEqual(self.post("decor/look", room="月球", part="wall", content="红色")["error"], "没有这个房间或这个部位")
        self.assertFalse(self.post("decor/look", item_id="bed", reset=True)["ok"])


if __name__ == "__main__":
    unittest.main()
