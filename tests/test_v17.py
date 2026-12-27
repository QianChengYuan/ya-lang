"""主干 P2-5 回归：依赖版本范围（语义化版本）与 `ya.lock` 可复现安装。

覆盖：
- `ya.versions`：精确版本、比较符、`^`/`~`、通配、组合（空格=同时满足、`||`=满足其一）、
  预发布版本规则、构建元数据忽略、非法写法报错；
- `ya.lock`：TOML 往返、内容指纹（忽略 `.ya_origin` 与 `__pycache__`）、格式版本校验；
- 端到端：范围解析取最高满足版本、锁文件钉住版本、`--locked` / `--update` / `--offline`
  行为、路径依赖范围校验、指纹被篡改时报错、旧式精确版本文案保持不变。
"""

from __future__ import annotations

import os
import subprocess
import sys
import tempfile
import tomllib
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
sys.path.insert(0, str(SRC))

from ya.lock import LOCK_NAME, LockEntry, LockError, Lockfile, package_fingerprint  # noqa: E402
from ya.registry import pack_project, write_to_index  # noqa: E402
from ya.versions import (  # noqa: E402
    VersionSpecError,
    highest_satisfying,
    parse_range,
    parse_version,
    satisfies,
)

MAIN = 'use demo\n\nfn main() {\n    print(demo.ver())\n}\n'


def _cli(*args: str, cwd: Path, env_extra: dict[str, str] | None = None) -> subprocess.CompletedProcess[str]:
    env = dict(os.environ)
    env["PYTHONPATH"] = str(SRC)
    env["PYTHONIOENCODING"] = "utf-8"
    env["PYTHONUTF8"] = "1"
    env.pop("YA_REGISTRY", None)
    if env_extra:
        env.update(env_extra)
    return subprocess.run(
        [sys.executable, "-m", "ya", *args],
        cwd=cwd, env=env, capture_output=True, text=True, encoding="utf-8",
    )


def _module_src(version: str) -> str:
    return f'pub fn ver() -> String {{ "{version}" }}\n'


def _make_pkg_at(pkg_root: Path, name: str, version: str, module_src: str | None = None) -> Path:
    (pkg_root / "src").mkdir(parents=True, exist_ok=True)
    (pkg_root / "ya.toml").write_text(
        f'[package]\nname = "{name}"\nversion = "{version}"\nentry = "src/main.ya"\n',
        encoding="utf-8", newline="\n",
    )
    (pkg_root / "src" / f"{name}.ya").write_text(
        module_src or _module_src(version), encoding="utf-8", newline="\n",
    )
    return pkg_root


def _nursery_pkg(nursery: Path, name: str, version: str) -> Path:
    """本地芽圃目录布局：`<芽圃>/<包名>/<版本>/`。"""
    return _make_pkg_at(nursery / name / version, name, version)


def _write_app(app: Path, deps: str, main_src: str = MAIN, registry: str = "") -> None:
    (app / "src").mkdir(parents=True, exist_ok=True)
    toml = '[package]\nname = "app"\nversion = "0.1.0"\nentry = "src/main.ya"\n\n'
    if registry:
        toml += f'[registry]\nurl = "{registry}"\n\n'
    toml += f"[dependencies]\n{deps}\n"
    (app / "ya.toml").write_text(toml, encoding="utf-8", newline="\n")
    (app / "src" / "main.ya").write_text(main_src, encoding="utf-8", newline="\n")


class VersionRangeTest(unittest.TestCase):
    def test_exact_and_comparators(self) -> None:
        self.assertTrue(satisfies("1.2.0", "1.2.0"))
        self.assertFalse(satisfies("1.2.1", "1.2.0"))
        self.assertTrue(parse_range("1.2.0").is_exact)
        self.assertIsNone(parse_range("^1.2.0").exact_text)
        self.assertTrue(satisfies("1.2.0", "=1.2.0"))
        self.assertTrue(satisfies("1.3.0", ">=1.2.0"))
        self.assertFalse(satisfies("1.1.0", ">=1.2.0"))
        self.assertTrue(satisfies("1.3.0", ">1.2.0"))
        self.assertFalse(satisfies("1.2.0", ">1.2.0"))
        self.assertTrue(satisfies("1.2.0", "<=1.2.0"))
        self.assertTrue(satisfies("1.1.0", "<1.2.0"))
        self.assertFalse(satisfies("1.2.0", "<1.2.0"))

    def test_caret_and_tilde(self) -> None:
        self.assertEqual(highest_satisfying(["1.2.0", "1.9.9", "2.0.0", "1.1.9"], "^1.2.0"), "1.9.9")
        self.assertEqual(highest_satisfying(["0.2.3", "0.2.9", "0.3.0"], "^0.2.3"), "0.2.9")
        self.assertEqual(highest_satisfying(["0.0.3", "0.0.4"], "^0.0.3"), "0.0.3")
        self.assertTrue(satisfies("1.7.0", "^1.2"))
        self.assertFalse(satisfies("2.0.0", "^1.2"))
        self.assertTrue(satisfies("0.9.0", "^0"))
        self.assertFalse(satisfies("1.0.0", "^0"))
        self.assertEqual(highest_satisfying(["1.2.0", "1.2.9", "1.3.0"], "~1.2.3"), "1.2.9")
        self.assertEqual(highest_satisfying(["1.2.0", "1.2.9", "1.3.0"], "~1.2"), "1.2.9")
        self.assertTrue(satisfies("1.9.0", "~1"))
        self.assertFalse(satisfies("2.0.0", "~1"))

    def test_wildcards_and_combinations(self) -> None:
        self.assertEqual(highest_satisfying(["1.0.0", "1.4.0", "2.0.0"], "1.x"), "1.4.0")
        self.assertEqual(highest_satisfying(["1.2.0", "1.2.7", "1.3.0"], "1.2.*"), "1.2.7")
        self.assertEqual(highest_satisfying(["0.1.0", "3.0.0"], "*"), "3.0.0")
        self.assertEqual(highest_satisfying(["1.0.0", "1.5.0", "2.1.0"], ">=1.2.0 <2.0.0"), "1.5.0")
        self.assertEqual(highest_satisfying(["1.4.0", "2.3.0", "3.0.0"], "^1.0 || ^2.0"), "2.3.0")
        self.assertIsNone(highest_satisfying(["1.0.0", "1.4.0"], ">=2.0.0"))

    def test_prerelease_and_build_metadata(self) -> None:
        self.assertLess(parse_version("1.2.0-beta.1"), parse_version("1.2.0"))
        self.assertLess(parse_version("1.2.0-beta.1"), parse_version("1.2.0-beta.2"))
        self.assertLess(parse_version("1.2.0-alpha"), parse_version("1.2.0-beta"))
        self.assertLess(parse_version("1.2.0-beta"), parse_version("1.2.0-beta.1"))
        # 预发布版本默认不满足任何范围
        self.assertFalse(satisfies("1.2.0-beta.1", "^1.0.0"))
        self.assertFalse(satisfies("1.2.0-beta.1", ">=1.0.0 <2.0.0"))
        # 范围里显式写到同主.次.补丁的预发布版本时才参与匹配
        self.assertTrue(satisfies("1.2.0-beta.2", ">=1.2.0-beta.1 <1.3.0"))
        self.assertFalse(satisfies("1.3.0-beta.1", ">=1.2.0-beta.1 <1.4.0"))
        # 构建元数据不参与比较
        self.assertEqual(parse_version("1.2.0+build.5").sort_key(), parse_version("1.2.0").sort_key())
        self.assertTrue(satisfies("1.2.0+build.5", "1.2.0"))

    def test_invalid_specs_and_versions(self) -> None:
        self.assertIsNone(parse_version("dev"))
        self.assertIsNone(parse_version("1.2.0-"))
        self.assertFalse(satisfies("dev", "^1.0.0"))
        for bad in ("^", ">=abc", "1.2.0 || ", "^^1.0.0"):
            with self.assertRaises(VersionSpecError, msg=bad) as ctx:
                parse_range(bad)
            self.assertTrue(ctx.exception.message)
            self.assertTrue(ctx.exception.hint)
        with self.assertRaises(VersionSpecError):
            parse_range("   ")


class LockfileTest(unittest.TestCase):
    def test_dump_load_roundtrip(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            lock = Lockfile(entries={
                "demo": LockEntry("demo", "1.4.0", "remote",
                                  registry="https://example.com/index.json", sha256="ab" * 32),
                "local": LockEntry("local", "0.2.0", "path", path="../local"),
            }, root=root)
            self.assertTrue(lock.save(root))
            self.assertFalse(lock.save(root), "内容没变时不应重写")

            text = (root / LOCK_NAME).read_text(encoding="utf-8")
            self.assertIn("version = 1", text)
            self.assertIn("[dependencies.demo]", text)
            self.assertIn('source = "path"', text)
            self.assertIn('path = "../local"', text)
            self.assertTrue(text.endswith("\n"))

            loaded = Lockfile.load(root)
            self.assertIsNotNone(loaded)
            demo = loaded.get("demo")
            self.assertEqual(demo.version, "1.4.0")
            self.assertEqual(demo.source, "remote")
            self.assertEqual(demo.registry, "https://example.com/index.json")
            self.assertEqual(demo.sha256, "ab" * 32)
            self.assertEqual(loaded.get("local").path, "../local")
            self.assertEqual(loaded.get("local").sha256, "")
            self.assertIsNone(loaded.get("missing"))

    def test_load_missing_and_invalid(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self.assertIsNone(Lockfile.load(root))
            (root / LOCK_NAME).write_text("version = 2\n", encoding="utf-8")
            with self.assertRaises(LockError):
                Lockfile.load(root)
            (root / LOCK_NAME).write_text("version = 1\n[dependencies]\ndemo = 1\n", encoding="utf-8")
            with self.assertRaises(LockError):
                Lockfile.load(root)
            (root / LOCK_NAME).write_text("version = 1\n[dependencies.demo]\nsource = \"cache\"\n", encoding="utf-8")
            with self.assertRaises(LockError):
                Lockfile.load(root)

    def test_package_fingerprint_ignores_noise(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            first = _make_pkg_at(base / "a", "demo", "1.0.0")
            second = _make_pkg_at(base / "b", "demo", "1.0.0")
            self.assertEqual(package_fingerprint(first), package_fingerprint(second))

            (second / ".ya_origin").write_text("https://example.com/index.json\n", encoding="utf-8")
            (second / "src" / "__pycache__").mkdir()
            (second / "src" / "__pycache__" / "x.pyc").write_bytes(b"\x00")
            self.assertEqual(package_fingerprint(first), package_fingerprint(second))

            (second / "src" / "demo.ya").write_text(_module_src("1.0.1"), encoding="utf-8")
            self.assertNotEqual(package_fingerprint(first), package_fingerprint(second))


class ProjectRangeAndLockTest(unittest.TestCase):
    def _env(self, tmp: Path) -> dict[str, str]:
        return {"YA_CACHE": str(tmp / "cache"), "YA_NURSERY": str(tmp / "nursery")}

    def test_range_picks_highest_and_lock_pins(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            nursery = base / "nursery"
            for version in ("1.2.0", "1.4.0", "2.0.0"):
                _nursery_pkg(nursery, "demo", version)
            app = base / "app"
            _write_app(app, 'demo = "^1.2.0"')
            env = self._env(base)

            fetch = _cli("fetch", cwd=app, env_extra=env)
            self.assertEqual(fetch.returncode, 0, fetch.stderr)
            self.assertIn("已就绪：demo 1.4.0（本地芽圃目录）", fetch.stdout)
            self.assertIn(f"已写入 {LOCK_NAME}", fetch.stdout)

            lock_text = (app / LOCK_NAME).read_text(encoding="utf-8")
            self.assertIn('version = "1.4.0"', lock_text)
            self.assertIn('source = "nursery"', lock_text)
            self.assertNotIn("sha256", lock_text)

            run = _cli("run", cwd=app, env_extra=env)
            self.assertEqual(run.returncode, 0, run.stderr)
            self.assertEqual(run.stdout, "1.4.0\n")

            # 芽圃目录里出现更高版本：锁文件钉住版本，不重新解析
            _nursery_pkg(nursery, "demo", "1.5.0")
            again = _cli("fetch", cwd=app, env_extra=env)
            self.assertEqual(again.returncode, 0, again.stderr)
            self.assertIn("已就绪：demo 1.4.0（本地芽圃目录，按 ya.lock 锁定）", again.stdout)
            self.assertIn(f"{LOCK_NAME} 无变化", again.stdout)
            pinned = _cli("run", cwd=app, env_extra=env)
            self.assertEqual(pinned.stdout, "1.4.0\n")

            # --update 忽略锁定版本，重新解析到范围内最高版本并更新锁文件
            updated = _cli("fetch", "--update", cwd=app, env_extra=env)
            self.assertEqual(updated.returncode, 0, updated.stderr)
            self.assertIn("已就绪：demo 1.5.0（本地芽圃目录）", updated.stdout)
            self.assertIn(f"已写入 {LOCK_NAME}", updated.stdout)
            after = _cli("run", cwd=app, env_extra=env)
            self.assertEqual(after.stdout, "1.5.0\n")

    def test_locked_flag_requires_matching_lock(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            nursery = base / "nursery"
            for version in ("1.2.0", "1.4.0", "2.0.0"):
                _nursery_pkg(nursery, "demo", version)
            env = self._env(base)

            fresh = base / "fresh"
            _write_app(fresh, 'demo = "^1.2.0"')
            no_lock = _cli("fetch", "--locked", cwd=fresh, env_extra=env)
            self.assertEqual(no_lock.returncode, 1)
            self.assertIn("错误[E0004]", no_lock.stderr)
            self.assertIn(f"没有 {LOCK_NAME}", no_lock.stderr)
            self.assertFalse((fresh / LOCK_NAME).exists())

            app = base / "app"
            _write_app(app, 'demo = "^1.2.0"')
            self.assertEqual(_cli("fetch", cwd=app, env_extra=env).returncode, 0)
            lock_before = (app / LOCK_NAME).read_bytes()

            # --locked 与 --update 互斥
            both = _cli("fetch", "--locked", "--update", cwd=app, env_extra=env)
            self.assertEqual(both.returncode, 1)
            self.assertIn("错误[E0003]", both.stderr)

            ok = _cli("fetch", "--locked", cwd=app, env_extra=env)
            self.assertEqual(ok.returncode, 0, ok.stderr)
            self.assertIn("按 ya.lock 锁定", ok.stdout)
            self.assertIn("未改写锁文件", ok.stdout)
            self.assertEqual((app / LOCK_NAME).read_bytes(), lock_before)

            # 声明范围改成不满足锁定版本：--locked 报错且不改锁文件
            _write_app(app, 'demo = "^2.0.0"')
            stale = _cli("fetch", "--locked", cwd=app, env_extra=env)
            self.assertEqual(stale.returncode, 1)
            self.assertIn("错误[E0004]", stale.stderr)
            self.assertIn("不满足", stale.stderr)
            self.assertEqual((app / LOCK_NAME).read_bytes(), lock_before)

            # 普通 fetch 重新解析并更新锁文件，之后 --locked 恢复可用
            resolved = _cli("fetch", cwd=app, env_extra=env)
            self.assertEqual(resolved.returncode, 0, resolved.stderr)
            self.assertIn("已就绪：demo 2.0.0", resolved.stdout)
            relocked = _cli("fetch", "--locked", cwd=app, env_extra=env)
            self.assertEqual(relocked.returncode, 0, relocked.stderr)

    def test_missing_version_and_exact_compat(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            nursery = base / "nursery"
            _nursery_pkg(nursery, "demo", "1.0.0")
            env = self._env(base)

            app = base / "app"
            _write_app(app, 'demo = "^2.0.0"')
            missing = _cli("fetch", cwd=app, env_extra=env)
            self.assertEqual(missing.returncode, 1)
            self.assertIn("错误[E0004]", missing.stderr)
            self.assertIn("找不到满足", missing.stderr)
            self.assertIn("可用版本：1.0.0", missing.stderr)
            self.assertFalse((app / LOCK_NAME).exists())

            # 旧式精确版本：错误文案与行为保持不变
            _write_app(app, 'demo = "1.9.9"')
            exact_missing = _cli("fetch", cwd=app, env_extra=env)
            self.assertEqual(exact_missing.returncode, 1)
            self.assertIn("找不到依赖「demo」的版本 1.9.9", exact_missing.stderr)

            _write_app(app, 'demo = "1.0.0"')
            exact_ok = _cli("fetch", cwd=app, env_extra=env)
            self.assertEqual(exact_ok.returncode, 0, exact_ok.stderr)
            self.assertIn("已就绪：demo 1.0.0（本地芽圃目录）", exact_ok.stdout)
            run = _cli("run", cwd=app, env_extra=env)
            self.assertEqual(run.returncode, 0, run.stderr)
            self.assertEqual(run.stdout, "1.0.0\n")

    def test_invalid_range_and_broken_lock_report_e0003(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            nursery = base / "nursery"
            _nursery_pkg(nursery, "demo", "1.0.0")
            env = self._env(base)
            app = base / "app"

            _write_app(app, 'demo = "^abc"')
            bad_range = _cli("fetch", cwd=app, env_extra=env)
            self.assertEqual(bad_range.returncode, 1)
            self.assertIn("错误[E0003]", bad_range.stderr)
            self.assertIn("写法不正确", bad_range.stderr)

            _write_app(app, 'demo = "^1.0.0"')
            (app / LOCK_NAME).write_text("version = 99\n", encoding="utf-8")
            bad_lock = _cli("fetch", cwd=app, env_extra=env)
            self.assertEqual(bad_lock.returncode, 1)
            self.assertIn("错误[E0003]", bad_lock.stderr)
            self.assertIn(f"{LOCK_NAME} 无法使用", bad_lock.stderr)

    def test_path_dependency_range_and_lock_record(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            lib = _make_pkg_at(base / "lib", "demo", "1.3.0")
            env = self._env(base)
            app = base / "app"
            _write_app(app, 'demo = { path = "../lib", version = "^1.0.0" }')

            fetch = _cli("fetch", cwd=app, env_extra=env)
            self.assertEqual(fetch.returncode, 0, fetch.stderr)
            self.assertIn("已就绪：demo 1.3.0（本地路径）", fetch.stdout)
            lock_text = (app / LOCK_NAME).read_text(encoding="utf-8")
            self.assertIn('source = "path"', lock_text)
            self.assertIn('path = "../lib"', lock_text)
            self.assertNotIn("sha256", lock_text)
            self.assertEqual(_cli("fetch", "--locked", cwd=app, env_extra=env).returncode, 0)

            # 路径依赖的版本范围不满足本地包时报 E0004
            _write_app(app, 'demo = { path = "../lib", version = "^2.0.0" }')
            mismatch = _cli("fetch", cwd=app, env_extra=env)
            self.assertEqual(mismatch.returncode, 1)
            self.assertIn("错误[E0004]", mismatch.stderr)
            self.assertIn("版本范围", mismatch.stderr)

            # 路径依赖的包内容变化不影响锁文件校验（本地可变目录）
            (lib / "src" / "demo.ya").write_text(_module_src("1.3.1"), encoding="utf-8")
            _write_app(app, 'demo = { path = "../lib", version = "^1.0.0" }')
            self.assertEqual(_cli("fetch", "--locked", cwd=app, env_extra=env).returncode, 0)

    def test_registry_range_offline_and_fingerprint(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            env = self._env(base)
            index_dir = base / "static_nursery"
            for version in ("1.0.0", "1.2.0", "1.3.0", "2.0.0"):
                pkg = _make_pkg_at(base / "pkgs" / version, "demo", version)
                zip_path, digest = pack_project(pkg, base / "zips" / version)
                write_to_index(zip_path, index_dir, digest)
            index_url = (index_dir / "index.json").as_uri()

            app = base / "app"
            _write_app(app, 'demo = "^1.2.0"', registry=index_url)
            fetch = _cli("fetch", cwd=app, env_extra=env)
            self.assertEqual(fetch.returncode, 0, fetch.stderr)
            self.assertIn("已就绪：demo 1.3.0（静态芽圃）", fetch.stdout)

            lock_data = tomllib.loads((app / LOCK_NAME).read_text(encoding="utf-8"))
            entry = lock_data["dependencies"]["demo"]
            self.assertEqual(entry["version"], "1.3.0")
            self.assertEqual(entry["source"], "remote")
            self.assertEqual(entry["registry"], index_url)
            self.assertEqual(len(entry["sha256"]), 64)

            run = _cli("run", cwd=app, env_extra=env)
            self.assertEqual(run.returncode, 0, run.stderr)
            self.assertEqual(run.stdout, "1.3.0\n")

            # 离线：命中本地缓存
            offline = _cli("fetch", "--offline", cwd=app, env_extra=env)
            self.assertEqual(offline.returncode, 0, offline.stderr)
            self.assertIn("本地缓存", offline.stdout)

            # 缓存内容被改动：指纹不一致时报错，且不覆盖锁文件
            lock_before = (app / LOCK_NAME).read_bytes()
            cached_src = Path(env["YA_CACHE"]) / "demo" / "1.3.0" / "src" / "demo.ya"
            cached_src.write_text(_module_src("1.3.0") + "// 改动\n", encoding="utf-8")
            tampered = _cli("fetch", cwd=app, env_extra=env)
            self.assertEqual(tampered.returncode, 1)
            self.assertIn("错误[E0004]", tampered.stderr)
            self.assertIn("指纹不一致", tampered.stderr)
            self.assertEqual((app / LOCK_NAME).read_bytes(), lock_before)

            # --update 重新解析并重新记录指纹
            relock = _cli("fetch", "--update", cwd=app, env_extra=env)
            self.assertEqual(relock.returncode, 0, relock.stderr)
            self.assertIn(f"已写入 {LOCK_NAME}", relock.stdout)
            self.assertNotEqual((app / LOCK_NAME).read_bytes(), lock_before)

            # 声明范围没有满足版本：列出索引里的可用版本
            _write_app(app, 'demo = "^3.0.0"', registry=index_url)
            missing = _cli("fetch", cwd=app, env_extra=env)
            self.assertEqual(missing.returncode, 1)
            self.assertIn("错误[E0004]", missing.stderr)
            self.assertIn("可用版本", missing.stderr)
            self.assertIn("2.0.0", missing.stderr)


if __name__ == "__main__":
    unittest.main()
