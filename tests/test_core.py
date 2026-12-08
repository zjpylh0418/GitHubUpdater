"""核心逻辑测试：不依赖界面，可直接 python -m unittest 跑。"""
from __future__ import annotations

import json
import shutil
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from ghupdater import config as cfgmod  # noqa: E402
from ghupdater import installer  # noqa: E402
from ghupdater.github import parse_repo, pick_asset, is_newer, asset_kind  # noqa: E402


class TestParseRepo(unittest.TestCase):
    def test_forms(self):
        cases = {
            "GopeedLab/gopeed": "GopeedLab/gopeed",
            "https://github.com/GopeedLab/gopeed": "GopeedLab/gopeed",
            "https://github.com/GopeedLab/gopeed/": "GopeedLab/gopeed",
            "https://github.com/GopeedLab/gopeed.git": "GopeedLab/gopeed",
            "git@github.com:GopeedLab/gopeed.git": "GopeedLab/gopeed",
            " https://github.com/zhongyang219/TrafficMonitor/releases ": "zhongyang219/TrafficMonitor",
        }
        for raw, want in cases.items():
            self.assertEqual(parse_repo(raw), want, raw)

    def test_bad(self):
        for bad in ("", "abc", "https://gitee.com/a/b"):
            with self.assertRaises(ValueError):
                parse_repo(bad)


class TestPickAsset(unittest.TestCase):
    def make(self, names):
        return {"tag_name": "v1.0", "assets": [
            {"name": n, "browser_download_url": "https://x/" + n} for n in names
        ]}

    def test_prefer_windows_zip(self):
        r = self.make([
            "app-darwin-arm64.zip", "app-linux-amd64.tar.gz",
            "app-windows-amd64.zip", "checksums.txt", "app-windows-amd64.exe",
        ])
        self.assertEqual(pick_asset(r)["name"], "app-windows-amd64.zip")

    def test_skip_mac_only(self):
        r = self.make(["app-darwin-arm64.zip", "app-darwin-x64.dmg"])
        self.assertIsNone(pick_asset(r))

    def test_pattern(self):
        r = self.make(["app-win-x64-portable.zip", "app-win-x64-setup.exe"])
        self.assertEqual(pick_asset(r, "setup")["name"], "app-win-x64-setup.exe")

    def test_kind(self):
        self.assertEqual(asset_kind("a.zip"), "portable")
        self.assertEqual(asset_kind("a.exe"), "installer")
        self.assertEqual(asset_kind("a.msi"), "installer")


class TestVersion(unittest.TestCase):
    def test_newer(self):
        self.assertTrue(is_newer("v1.7.2", "v1.6.9"))
        self.assertFalse(is_newer("v1.7.2", "v1.7.2"))
        self.assertTrue(is_newer("v1.10.0", "v1.9.9"))
        self.assertTrue(is_newer("v1.0", ""))
        self.assertFalse(is_newer("v1.0", "v1.0.0"))


class TestInstallRollback(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="ghup_"))
        self.cfg = dict(cfgmod.DEFAULT_CONFIG)
        self.cfg["install_root"] = str(self.tmp / "apps")
        self.app = {"repo": "demo/app", "name": "DemoApp", "install_dir": ""}
        self.paths = installer.app_paths(self.cfg, self.app)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def make_zip(self, version: str, nested: bool = False) -> Path:
        z = self.tmp / f"demo-{version}.zip"
        with zipfile.ZipFile(z, "w") as zf:
            if nested:
                zf.writestr(f"DemoApp-{version}/app.exe", f"binary-{version}")
                zf.writestr(f"DemoApp-{version}/readme.txt", version)
            else:
                zf.writestr("app.exe", f"binary-{version}")
        return z

    def test_install_then_rollback(self):
        # 装 v1
        z1 = self.make_zip("v1.0")
        ok, msg = installer._install_portable(self.paths, z1, "v1.0", "", self.cfg)
        self.assertTrue(ok, msg)
        meta = {"tag": "v1.0"}
        cfgmod.save_meta(self.paths["base"], meta)
        self.assertEqual((self.paths["current"] / "app.exe").read_text(), "binary-v1.0")

        # 升级 v2，v1 应进 backups
        z2 = self.make_zip("v2.0", nested=True)
        ok, msg = installer._install_portable(self.paths, z2, "v2.0", "v1.0", self.cfg)
        self.assertTrue(ok, msg)
        self.assertEqual((self.paths["current"] / "app.exe").read_text(), "binary-v2.0")
        backups = installer.list_backups(self.cfg, self.app)
        self.assertIn("v1.0", [b["tag"] for b in backups])

        # 回滚 v1
        meta = cfgmod.load_meta(self.paths["base"])
        meta["tag"] = "v2.0"
        cfgmod.save_meta(self.paths["base"], meta)
        res = installer.rollback(self.cfg, self.app, "v1.0")
        self.assertTrue(res.ok, res.message)
        self.assertEqual((self.paths["current"] / "app.exe").read_text(), "binary-v1.0")
        self.assertEqual(cfgmod.load_meta(self.paths["base"])["tag"], "v1.0")
        # 回滚后 v2 也应留档，能再切回去
        self.assertIn("v2.0", [b["tag"] for b in installer.list_backups(self.cfg, self.app)])

    def test_rollback_without_meta_tag(self):
        """扫描进来的绿色包没有版本记录时，回滚也必须真的换掉文件。"""
        z1 = self.make_zip("v1.0")
        ok, msg = installer._install_portable(self.paths, z1, "v1.0", "", self.cfg)
        self.assertTrue(ok, msg)
        z2 = self.make_zip("v2.0")
        ok, msg = installer._install_portable(self.paths, z2, "v2.0", "v1.0", self.cfg)
        self.assertTrue(ok, msg)
        self.assertEqual((self.paths["current"] / "app.exe").read_text(), "binary-v2.0")

        # 故意不写 meta：cur_tag 为空
        res = installer.rollback(self.cfg, self.app, "v1.0")
        self.assertTrue(res.ok, res.message)
        self.assertEqual((self.paths["current"] / "app.exe").read_text(), "binary-v1.0")
        # 回滚前的版本要留档，别丢
        self.assertTrue(any("当前版本" in b["tag"]
                            for b in installer.list_backups(self.cfg, self.app)))

    def test_inplace_install_keeps_own_folder(self):
        """就地管理：更新写进用户自己的目录，备份放同盘隐藏目录。"""
        own = self.tmp / "MyTool"
        own.mkdir()
        (own / "app.exe").write_text("binary-old")
        app = {"repo": "demo/app", "name": "MyTool", "local_dir": str(own),
               "install_dir": "", "asset_pattern": ""}
        paths = installer.app_paths(self.cfg, app)
        self.assertEqual(paths["current"], own)
        self.assertEqual(paths["backups"].parent, own.parent)

        z = self.make_zip("v9.0")
        ok, msg = installer._install_portable(paths, z, "v9.0", "v1.0", self.cfg)
        self.assertTrue(ok, msg)
        self.assertEqual((own / "app.exe").read_text(), "binary-v9.0")
        self.assertTrue((paths["backups"] / "v1.0" / "app.exe").exists())

    def test_manual_backup_keeps_files(self):
        """手动备份：复制一份，正在用的文件不能被搬走。"""
        own = self.tmp / "ToolB"
        own.mkdir()
        (own / "app.exe").write_text("binary-now")
        app = {"repo": "demo/b", "name": "ToolB", "local_dir": str(own),
               "install_dir": "", "asset_pattern": ""}
        res = installer.backup_current(self.cfg, app)
        self.assertTrue(res.ok, res.message)
        self.assertEqual((own / "app.exe").read_text(), "binary-now")
        paths = installer.app_paths(self.cfg, app)
        bak = [b for b in installer.list_backups(self.cfg, app)]
        self.assertTrue(bak, "备份列表为空")
        self.assertTrue((bak[0]["path"] / "app.exe").exists())
        self.assertTrue(str(bak[0]["path"]).startswith(str(paths["backups"])))

    def test_detect_local_version(self):
        """扫进来的绿色包没有安装记录时，要从目录名/说明文件认出已装版本。"""
        d = self.tmp / "MyTool-2.3.1"
        (d / "bin").mkdir(parents=True)
        (d / "bin" / "tool.exe").write_text("x")
        self.assertEqual(installer.detect_local_version(d), "v2.3.1")

        d2 = self.tmp / "ToolB"
        d2.mkdir()
        (d2 / "README.txt").write_text("ToolB\ncurrent version: 1.4.2\n", encoding="utf-8")
        self.assertEqual(installer.detect_local_version(d2), "v1.4.2")

        app = {"repo": "demo/b", "name": "ToolB", "local_dir": str(d2),
               "install_dir": "", "asset_pattern": ""}
        cur, installed = installer.current_state(self.cfg, app)
        self.assertTrue(installed)
        self.assertEqual(cur, "v1.4.2")

    def test_scanned_installed_but_dir_gone(self):
        """扫进来的算已安装；但目录被删掉以后要当未安装，好让用户重新装。"""
        d = self.tmp / "Portable" / "app"
        d.mkdir(parents=True)
        (d / "app.exe").write_text("x")
        app = {"repo": "demo/p", "name": "p", "local_dir": str(self.tmp / "Portable"),
               "install_dir": "", "asset_pattern": ""}
        cur, installed = installer.current_state(self.cfg, app)
        self.assertTrue(installed)
        self.assertEqual(cur, "")          # 认不出版本，但确实已装

        shutil.rmtree(self.tmp / "Portable")
        cur, installed = installer.current_state(self.cfg, app)
        self.assertFalse(installed)
        self.assertEqual(cur, "")

    def test_reject_path_traversal(self):
        bad = self.tmp / "bad.zip"
        with zipfile.ZipFile(bad, "w") as zf:
            zf.writestr("../evil.exe", "x")
        ok, msg = installer._install_portable(self.paths, bad, "v1", "", self.cfg)
        self.assertFalse(ok)

    def test_uninstall_safety(self):
        from ghupdater import uninstaller
        ok, why = uninstaller._safe_to_delete(Path.home())
        self.assertFalse(ok)
        ok2, _ = uninstaller._safe_to_delete(Path("C:/"))
        self.assertFalse(ok2)


if __name__ == "__main__":
    unittest.main(verbosity=2)