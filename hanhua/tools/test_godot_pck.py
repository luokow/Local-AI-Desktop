import hashlib
import struct
import tempfile
import unittest
from pathlib import Path

import godot_pck
import godot_dialogic
import godot3_dialogic

SCENE = b'[gd_scene format=3]\n[node name="Title" type="Label"]\ntext = "Play now"\n'
DIALOG = "[background arg=\"res://room.png\"]\n안녕하세요. #id:12aa\n# comment\n- 시작한다 #id:12ab\n".encode()


def pack_fixture(path, version, files, *, flags=2):
    if version == 1:
        directory = bytearray(struct.pack("<I", len(files)))
        for name, content in files.items():
            encoded = name.encode()
            padded = encoded + bytes(-len(encoded) % 4)
            directory.extend(struct.pack("<I", len(padded)) + padded)
            directory.extend(struct.pack("<QQ16s", 0, len(content), hashlib.md5(content).digest()))
        data_start = 84 + len(directory)
        data = bytearray()
        cursor = data_start
        position = 4
        for name, content in files.items():
            encoded = name.encode()
            padded = encoded + bytes(-len(encoded) % 4)
            position += 4 + len(padded)
            struct.pack_into("<Q", directory, position, cursor)
            position += 32
            data.extend(content)
            cursor += len(content)
        head = struct.pack("<4s4I", b"GDPC", 1, 3, 3, 4)
        path.write_bytes(head + bytes(84 - len(head)) + directory + data)
        return
    directory = bytearray(struct.pack("<I", len(files)))
    data = bytearray()
    for name, content in files.items():
        encoded = name.encode()
        padded = encoded + bytes(-len(encoded) % 4)
        directory.extend(struct.pack("<I", len(padded)) + padded)
        directory.extend(struct.pack("<QQ16sI", len(data), len(content), hashlib.md5(content).digest(), 0))
        data.extend(content)
    base = 112 if version == 3 else 96 + len(directory)
    head = struct.pack("<4s5IQ", b"GDPC", version, 4, 5, 0, flags, base)
    if version == 3:
        archive = head + struct.pack("<Q", base + len(data)) + bytes(base - 40) + data + directory
    else:
        archive = head + bytes(96 - len(head)) + directory + data
    path.write_bytes(archive)


def embed_fixture(path, files):
    prefix = b"MZ" + bytes(4094)
    packed = path.with_suffix(".pck")
    pack_fixture(packed, 3, files)
    content = packed.read_bytes()
    packed.unlink()
    path.write_bytes(prefix + content + struct.pack("<Q4s", len(content), b"GDPC"))


class GodotPckTests(unittest.TestCase):
    def test_dialogic_1_json_keeps_nonvisible_metadata_and_translates_choices(self):
        raw = (b'{\r\n\t"events": [{"event_id":"dialogic_001","text":"Welcome"},'
               b'{"event_id":"dialogic_010","question":"Continue?"},'
               b'{"event_id":"dialogic_011","choice":"Yes","condition":"coins > 2"}]\r\n}')
        self.assertEqual(["Welcome", "Continue?", "Yes"], godot3_dialogic.sources(raw))
        self.assertEqual([], godot3_dialogic.sources(b'{"events":[{"event_id":"dialogic_001","text":":yold:"}]}'))
        output, used = godot3_dialogic.translate(raw, {"Welcome": "欢迎", "Yes": "是"})
        value = __import__("json").loads(output.decode())
        self.assertEqual("欢迎", value["events"][0]["text"])
        self.assertEqual("Continue?", value["events"][1]["question"])
        self.assertEqual("是", value["events"][2]["choice"])
        self.assertEqual("coins > 2", value["events"][2]["condition"])
        self.assertEqual({"Welcome", "Yes"}, used)
        with self.assertRaises(ValueError):
            godot3_dialogic.translate(b'{"events":[{"event_id":"dialogic_001","text":"[i]Hi {hero}[/i]"}]}', {"[i]Hi {hero}[/i]": "你好"})

    def test_dialogic_1_character_uses_only_the_runtime_display_field(self):
        raw = b'{"id":"character-1.json","name":"Shepherd","display_name":"Pastor","display_name_bool":false,"nickname":"Shep"}'
        self.assertEqual(["Shepherd"], godot3_dialogic.character_sources(raw))
        output, used = godot3_dialogic.translate_character(raw, {"Shepherd": "牧羊人"})
        value = __import__("json").loads(output)
        self.assertEqual("Shepherd", value["name"])
        self.assertEqual("牧羊人", value["display_name"])
        self.assertTrue(value["display_name_bool"])
        self.assertEqual("character-1.json", value["id"])
        self.assertEqual({"Shepherd"}, used)
        shown = b'{"id":"character-2.json","name":"Shepherd","display_name":"The Shepherd","display_name_bool":true}'
        self.assertEqual(["The Shepherd"], godot3_dialogic.character_sources(shown))
        out, _ = godot3_dialogic.translate_character(shown, {"The Shepherd": "牧羊人"})
        self.assertEqual("Shepherd", __import__("json").loads(out)["name"])
        self.assertEqual([], godot3_dialogic.character_sources(b'{"id":"x","name":":3","display_name_bool":false}'))
        self.assertEqual([], godot3_dialogic.character_sources(b'{"id":"x","name":"[i]{hero}[/i]","display_name_bool":false}'))
        token = b'{"id":"x","name":"Big :cat:","display_name_bool":false}'
        with self.assertRaises(ValueError):
            godot3_dialogic.translate_character(token, {"Big :cat:": "大猫"})
        self.assertEqual([], godot3_dialogic.character_sources(b'{"id":"x","name":"Shepherd"}'))
        raw_crlf = b'{\r\n"id":"x",\r\n"name":"Shepherd",\r\n"display_name_bool":false\r\n}'
        out, _ = godot3_dialogic.translate_character(raw_crlf, {"Shepherd":"牧羊人"})
        self.assertNotIn(b"\r\r\n", out)

    def test_v1_embedded_dialogic_and_scene_write_back(self):
        exe = self.root / "game.exe"
        assets = {
            "project.godot": b"config_version=5",
            "menu.tscn": SCENE,
            "dialogic/timelines/opening.json": b'{"events":[{"event_id":"dialogic_001","text":"Welcome"},{"event_id":"dialogic_011","choice":"Start"}]}',
        }
        pack_fixture(self.pack, 1, assets)
        data = bytearray(self.pack.read_bytes())
        self.pack.unlink()
        prefix = b"MZ" + bytes(2046)
        position = 88
        for _ in assets:
            length, = struct.unpack_from("<I", data, position)
            position += 4 + length
            offset, = struct.unpack_from("<Q", data, position)
            struct.pack_into("<Q", data, position, offset + len(prefix))
            position += 32
        exe.write_bytes(prefix + data + struct.pack("<Q4s", len(data), b"GDPC"))
        self.assertEqual(["Play now", "Welcome", "Start"], godot_pck.visible_sources(self.root))
        self.assertEqual(3, godot_pck.write_translation(self.root, {"Play now": "开始", "Welcome": "欢迎", "Start": "启动"}))
        with exe.open("rb") as handle:
            pack = godot_pck._index(handle, godot_pck._embedded_start(exe))
            self.assertIn("欢迎".encode(), godot_pck._payload(handle, pack.entries["dialogic/timelines/opening.json"]))
            self.assertIn("开始".encode(), godot_pck._payload(handle, pack.entries["menu.tscn"]))

    def test_dialogic_escaped_colons_are_player_punctuation(self):
        raw = b"Mayor: Listen\\: now. #id:01\nFriday\\: 12\\:35\n"
        self.assertEqual(["Listen: now.", "Friday: 12:35"], godot_dialogic.sources(raw))
        result, hits = godot_dialogic.translate(raw, {"Listen: now.": "听好了：就是现在。", "Friday: 12:35": "周五 12:35"})
        self.assertEqual("Mayor: 听好了：就是现在。 #id:01\n周五 12\\:35\n", result.decode())
        self.assertEqual(2, len(hits))

    def test_editor_plugin_scenes_are_not_game_menu_candidates(self):
        from test_godot_binary_scene import fixture
        assets = dict(self.files)
        assets["addons/dialogic/Editor/options.tscn.remap"] = b'path="res://.godot/editor.scn"'
        assets[".godot/editor.scn"] = fixture()
        assets["addons/dialogic/test.dtl"] = b"Tooling: Preview the template\n"
        pack_fixture(self.pack, 3, assets)
        self.assertEqual(["Play now"], godot_pck.visible_sources(self.root))
        assets["scenes/title.tscn.remap"] = b'path="res://.godot/menu.scn"'
        assets[".godot/menu.scn"] = fixture()
        pack_fixture(self.pack, 3, assets)
        self.assertEqual(["Play now", "Welcome", "Play", "Quit"], godot_pck.visible_sources(self.root))

    def test_windows_pck_section_size_tracks_written_executable(self):
        exe = self.root / "game.exe"
        embed_fixture(exe, self.files)
        data = bytearray(exe.read_bytes())
        section_at = 64 + 24 + 224
        struct.pack_into("<I", data, 60, 64)
        data[64:68] = b"PE\0\0"
        struct.pack_into("<H", data, 64 + 6, 1)
        struct.pack_into("<H", data, 64 + 20, 224)
        struct.pack_into("<H", data, 64 + 24, 0x10b)
        data[section_at:section_at+3] = b"pck"
        struct.pack_into("<II", data, section_at+16, len(data)-4096, 4096)
        exe.write_bytes(data)
        godot_pck.write_translation(self.root, {"Play now": "开始"})
        after = exe.read_bytes()
        self.assertEqual((len(after)-4096, 4096), struct.unpack_from("<II", after, section_at+16))

    def test_v2_embedded_exports_use_declared_absolute_or_relative_file_base(self):
        exe = self.root / "release.exe"
        prefix = b"MZ" + bytes(2046)
        for flags in (0, 2):
            with self.subTest(flags=flags):
                pack_fixture(self.pack, 2, self.files, flags=flags)
                data = bytearray(self.pack.read_bytes())
                self.pack.unlink()
                if not flags:
                    base = struct.unpack_from("<Q", data, 24)[0]
                    struct.pack_into("<Q", data, 24, base + len(prefix))
                exe.write_bytes(prefix + data + struct.pack("<Q4s", len(data), b"GDPC"))
                self.assertEqual(["Play now"], godot_pck.visible_sources(self.root))
                self.assertEqual(1, godot_pck.write_translation(self.root, {"Play now": "立即开始"}))
                with exe.open("rb") as handle:
                    pack = godot_pck._index(handle, godot_pck._embedded_start(exe))
                    self.assertIn("立即开始".encode(), godot_pck._payload(handle, pack.entries["main.tscn"]))

    def test_existing_dialogic_conditional_choice_keeps_its_expression(self):
        raw = b"- Atirar a melancia [if {hasMelancia} == true]\n"
        self.assertEqual(["Atirar a melancia"], godot_dialogic.sources(raw))
        output, used = godot_dialogic.translate(raw, {"Atirar a melancia": "扔西瓜"})
        self.assertEqual("- 扔西瓜 [if {hasMelancia} == true]\n", output.decode())
        self.assertEqual({"Atirar a melancia"}, used)

    def test_timeline_translates_visible_spans_without_touching_commands_or_other_occurrences(self):
        text = ('\ufeff# Talk to me\r\njoin Clerk left\r\n'
                'Clerk (happy): Talk to me #id:a1\r\n'
                '\t- Go back | [if {Coins} > 2] #id:a2\r\n'
                'set {Caption} = "Talk to me"\r\njump exit\r\n'
                '\tClerk: Wait [pause=1] for {name}. #id:a3\r\n')
        raw = text.encode()
        self.assertEqual(["Talk to me", "Go back", "Wait [pause=1] for {name}."], godot_dialogic.sources(raw))
        out, used = godot_dialogic.translate(raw, {"Talk to me":"和我说说话", "Go back":"返回"})
        self.assertEqual({"Talk to me", "Go back"}, used)
        self.assertEqual(text.replace(": Talk to me #", ": 和我说说话 #").replace("- Go back |", "- 返回 |"), out.decode())
        with self.assertRaises(ValueError):
            godot_dialogic.translate(raw, {"Wait [pause=1] for {name}.":"等一下。"})

    def test_only_registered_chinese_resources_affect_inspection(self):
        assets = dict(self.files, **{"menu.zh.translation": b"table"})
        pack_fixture(self.pack, 3, assets)
        self.assertEqual("ready", godot_pck.inspect(self.root)["outcome"])
        assets["project.godot"] = b'[internationalization]\nlocale/translations=PackedStringArray("res://menu.zh.translation")\n'
        pack_fixture(self.pack, 3, assets)
        self.assertIn("已注册中文", godot_pck.inspect(self.root)["message"])
        with self.assertRaises(ValueError):
            godot_pck.write_translation(self.root, {"Play now":"开始"})

    def test_godot3_locale_section_registers_chinese_translation(self):
        project = b'[locale]\ntranslations=PoolStringArray("res://menu.zh_CN.translation")\n'
        pack_fixture(self.pack, 1, dict(self.files, **{"project.godot": project, "menu.zh_CN.translation": b"table"}))
        self.assertIn("已注册中文", godot_pck.inspect(self.root)["message"])

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.pack = self.root / "game.pck"
        self.files = {"project.godot": b"config_version=5", "main.tscn": SCENE, "music.ogg": bytes(range(255))}

    def test_both_directories_resolve_offsets_after_translation(self):
        for version in (1, 2, 3):
            with self.subTest(version=version):
                pack_fixture(self.pack, version, self.files)
                self.assertEqual(["Play now"], godot_pck.visible_sources(self.root))
                self.assertEqual(1, godot_pck.write_translation(self.root, {"Play now": "立即开始"}))
                with self.pack.open("rb") as handle:
                    pack = godot_pck._index(handle)
                    for name, original in self.files.items():
                        entry = pack.entries[name]
                        handle.seek(entry.start)
                        expected = original.replace(b"Play now", "立即开始".encode()) if name.endswith(".tscn") else original
                        self.assertEqual(expected, handle.read(entry.size))
                        self.assertEqual(hashlib.md5(expected).digest(), entry.digest)

    def test_encrypted_remapped_and_corrupt_have_no_candidates(self):
        pack_fixture(self.pack, 3, self.files, flags=3)
        self.assertEqual("unsupported", godot_pck.inspect(self.root)["outcome"])
        for suffix in (".remap", ".import"):
            pack_fixture(self.pack, 3, dict(self.files, **{"main.tscn" + suffix: b'path="res://imported.scn"'}))
            self.assertEqual("unsupported", godot_pck.inspect(self.root)["outcome"])
        pack_fixture(self.pack, 3, self.files)
        self.pack.write_bytes(self.pack.read_bytes().replace(b"Play now", b"Play new"))
        self.assertEqual("unsupported", godot_pck.inspect(self.root)["outcome"])
        self.pack.write_bytes(b"GDPC")
        self.assertEqual(0, godot_pck.inspect(self.root)["source_count"])

    def test_embedded_archive_writes_scene_and_dialogue_without_modifying_stub(self):
        executable = self.root / "game.exe"
        files = {
            "project.godot": b"config_version=5",
            "menu.tscn": SCENE,
            "story.dtl": DIALOG,
            "music.ogg": bytes(range(255)),
        }
        embed_fixture(executable, files)
        before_stub = executable.read_bytes()[:4096]
        self.assertEqual(["Play now", "안녕하세요.", "시작한다"], godot_pck.visible_sources(self.root))
        self.assertEqual(3, godot_pck.write_translation(self.root, {
            "Play now": "开始游戏", "안녕하세요.": "你好。", "시작한다": "开始",
        }))
        self.assertEqual(before_stub, executable.read_bytes()[:4096])
        with executable.open("rb") as handle:
            pack = godot_pck._index(handle, godot_pck._embedded_start(executable))
            scene = pack.entries["menu.tscn"]
            dialog = pack.entries["story.dtl"]
            handle.seek(scene.start)
            self.assertIn("开始游戏".encode(), handle.read(scene.size))
            handle.seek(dialog.start)
            dialog_data = handle.read(dialog.size)
            self.assertIn("你好。".encode(), dialog_data)
            self.assertIn(b"#id:12aa", dialog_data)
