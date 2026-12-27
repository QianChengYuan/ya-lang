"""v0.8 补充测试：静态芽圃远程依赖拉取、缓存离线复用、安全校验与打包发布。"""

from __future__ import annotations

import functools
import hashlib
import http.server
import json
import os
import subprocess
import sys
import tempfile
import threading
import unittest
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
TOOLS = ROOT / "tools"
sys.path.insert(0, str(SRC))
sys.path.insert(0, str(TOOLS))

import build_site  # noqa: E402
from ya.registry import pack_project  # noqa: E402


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


def _make_pkg(parent: Path, name: str, version: str, module_src: str, filename: str | None = None) -> Path:
    pkg = parent / name
    (pkg / "src").mkdir(parents=True, exist_ok=True)
    (pkg / "ya.toml").write_text(
        f'[package]\nname = "{name}"\nversion = "{version}"\nentry = "src/main.ya"\n',
        encoding="utf-8", newline="\n",
    )
    (pkg / "src" / (filename or f"{name}.ya")).write_text(module_src, encoding="utf-8", newline="\n")
    return pkg


class StaticRegistryTest(unittest.TestCase):
    def test_http_fetch_cache_and_offline_reuse(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_dir = Path(tmp)
            server_root = tmp_dir / "server"
            pkg = _make_pkg(
                tmp_dir / "pkgs", "greet_plus", "1.2.0",
                'pub fn hi(name: String) -> String { "远程你好，" + name }\n',
            )
            # 打包并用 CLI ya pack --index 更新服务端静态目录索引
            index_dir = server_root / "nursery"
            pack_res = _cli("pack", "--index", str(index_dir), cwd=pkg)
            self.assertEqual(pack_res.returncode, 0, pack_res.stderr)
            idx_json = json.loads((index_dir / "index.json").read_text(encoding="utf-8"))
            self.assertIn("greet_plus", idx_json["packages"])
            self.assertIn("1.2.0", idx_json["packages"]["greet_plus"])

            class _QuietHandler(http.server.SimpleHTTPRequestHandler):
                def log_message(self, format: str, *args: object) -> None:
                    pass

            handler = functools.partial(_QuietHandler, directory=str(server_root))
            httpd = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
            thread = threading.Thread(target=httpd.serve_forever, daemon=True)
            thread.start()
            port = httpd.server_address[1]
            index_url = f"http://127.0.0.1:{port}/nursery/index.json"

            cache = tmp_dir / "cache"
            nursery_empty = tmp_dir / "empty_nursery"
            env_extra = {"YA_CACHE": str(cache), "YA_NURSERY": str(nursery_empty)}

            app = tmp_dir / "app"
            (app / "src").mkdir(parents=True)
            (app / "ya.toml").write_text(
                f'[package]\nname = "app"\nversion = "0.1.0"\nentry = "src/main.ya"\n\n'
                f'[registry]\nurl = "{index_url}"\n\n'
                f'[dependencies]\ngreet_plus = "1.2.0"\n',
                encoding="utf-8", newline="\n",
            )
            (app / "src" / "main.ya").write_text(
                'use greet_plus\n\nfn main() {\n    print(greet_plus.hi("小芽"))\n}\n',
                encoding="utf-8", newline="\n",
            )

            try:
                fetch = _cli("fetch", cwd=app, env_extra=env_extra)
                self.assertEqual(fetch.returncode, 0, fetch.stderr)
                self.assertIn("静态芽圃", fetch.stdout)
                self.assertTrue((cache / "greet_plus" / "1.2.0" / ".ya_origin").is_file())

                run1 = _cli("run", cwd=app, env_extra=env_extra)
                self.assertEqual(run1.returncode, 0, run1.stderr)
                self.assertEqual(run1.stdout, "远程你好，小芽\n")

                # 第二次运行不再触发下载（服务器日志无新 GET 请求则难以精确断言，直接关服验证）
                httpd.shutdown()
                httpd.server_close()
                thread.join(timeout=5)

                # 关掉 HTTP 服务后：离线 fetch 命中缓存、ya run 仍能正常运行
                offline_fetch = _cli("fetch", "--offline", cwd=app, env_extra=env_extra)
                self.assertEqual(offline_fetch.returncode, 0, offline_fetch.stderr)
                self.assertIn("本地缓存", offline_fetch.stdout)

                run_offline = _cli("run", cwd=app / "src", env_extra=env_extra)
                self.assertEqual(run_offline.returncode, 0, run_offline.stderr)
                self.assertEqual(run_offline.stdout, "远程你好，小芽\n")

                # 缓存清空且服务已关闭：报清晰的中文 E0004
                (cache / "greet_plus").rename(tmp_dir / "cache_backup")
                run_no_cache = _cli("run", cwd=app, env_extra=env_extra)
                self.assertEqual(run_no_cache.returncode, 1)
                self.assertIn("错误[E0004]", run_no_cache.stderr)
                self.assertIn("下载失败", run_no_cache.stderr)
            finally:
                try:
                    httpd.shutdown()
                except Exception:
                    pass
                httpd.server_close()

    def test_security_and_version_errors(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_dir = Path(tmp)
            cache = tmp_dir / "cache"
            nursery_empty = tmp_dir / "empty_nursery"
            env_extra = {"YA_CACHE": str(cache), "YA_NURSERY": str(nursery_empty)}
            n_dir = tmp_dir / "nursery_httpdir"
            n_dir.mkdir()

            pkg = _make_pkg(tmp_dir / "src_pkgs", "safe_pkg", "1.0.0", "pub fn x() -> Int { 1 }\n")
            zip_path, digest = pack_project(pkg, tmp_dir / "zips")

            def write_index(entry_override: dict, ver: str = "1.0.0") -> str:
                import shutil
                shutil.copy2(zip_path, n_dir / zip_path.name)
                entry = {"url": zip_path.name, "sha256": digest}
                entry.update(entry_override)
                (n_dir / "index.json").write_text(json.dumps({
                    "packages": {"safe_pkg": {ver: entry}},
                }), encoding="utf-8")
                return (n_dir / "index.json").as_uri()

            def try_run_with_toml(dep_toml: str, reg_toml: str = "") -> subprocess.CompletedProcess[str]:
                app = tmp_dir / "app_err"
                (app / "src").mkdir(parents=True, exist_ok=True)
                (app / "src" / "main.ya").write_text("fn main() {}\n", encoding="utf-8")
                (app / "ya.toml").write_text(
                    '[package]\nname = "app"\nversion = "0.1.0"\nentry = "src/main.ya"\n\n'
                    f"[dependencies]\n{dep_toml}\n{reg_toml}",
                    encoding="utf-8", newline="\n",
                )
                return _cli("fetch", cwd=app, env_extra=env_extra)

            # 1. 版本不存在：列出可用版本
            uri = write_index({}, ver="1.0.0")
            r1 = try_run_with_toml('safe_pkg = "9.9.9"', f'[registry]\nurl = "{uri}"\n')
            self.assertEqual(r1.returncode, 1)
            self.assertIn("错误[E0004]", r1.stderr)
            self.assertIn("可用版本", r1.stderr)

            # 2. sha256 篡改不匹配：拒绝入库
            uri = write_index({"sha256": "0" * 64})
            r2 = try_run_with_toml('safe_pkg = "1.0.0"', f'[registry]\nurl = "{uri}"\n')
            self.assertEqual(r2.returncode, 1)
            self.assertIn("校验失败", r2.stderr)
            self.assertFalse((cache / "safe_pkg" / "1.0.0").exists())

            # 3. 包名不匹配：索引里以 wrong_name 条目指向 safe_pkg 的 zip，解压后校验包名不符
            (n_dir / "index.json").write_text(json.dumps({
                "packages": {
                    "wrong_name": {"1.0.0": {"url": zip_path.name, "sha256": digest}},
                },
            }), encoding="utf-8")
            r3 = try_run_with_toml(
                'wrong_name = "1.0.0"',
                f'[registry]\nurl = "{(n_dir / "index.json").as_uri()}"\n',
            )
            self.assertEqual(r3.returncode, 1)
            self.assertIn("错误[E0004]", r3.stderr)
            self.assertIn("包名是「safe_pkg」", r3.stderr)

            # 4. Zip Slip 路径穿越：含 ../evil.txt 与绝对路径的恶意 zip
            evil_zip = n_dir / "evil.zip"
            with zipfile.ZipFile(evil_zip, "w") as zf:
                zf.writestr("ya.toml", '[package]\nname = "evil_pkg"\nversion = "1.0.0"\n')
                zf.writestr("../evil_escape.txt", "should never be written")
            evil_sha = hashlib.sha256(evil_zip.read_bytes()).hexdigest()
            (n_dir / "index.json").write_text(json.dumps({
                "packages": {"evil_pkg": {"1.0.0": {"url": "evil.zip", "sha256": evil_sha}}},
            }), encoding="utf-8")
            r4 = try_run_with_toml(
                'evil_pkg = "1.0.0"',
                f'[registry]\nurl = "{(n_dir / "index.json").as_uri()}"\n',
            )
            self.assertEqual(r4.returncode, 1)
            self.assertIn("不安全的文件路径", r4.stderr)
            self.assertFalse((cache / "evil_escape.txt").exists())
            self.assertFalse((tmp_dir / "evil_escape.txt").exists())

            # 5. 未配置 registry：保持离线且报原有提示文案（兼容 v0.5 行为）
            r5 = try_run_with_toml('safe_pkg = "1.0.0"')
            self.assertEqual(r5.returncode, 1)
            self.assertIn("找不到依赖「safe_pkg」的版本 1.0.0", r5.stderr)

            # 6. 未知依赖字段与 path/registry 混写报 E0003
            r6 = try_run_with_toml('safe_pkg = { version = "1.0.0", bogus = 1 }')
            self.assertEqual(r6.returncode, 1)
            self.assertIn("错误[E0003]", r6.stderr)
            r7 = try_run_with_toml('safe_pkg = { path = "../x", registry = "' + uri + '" }')
            self.assertEqual(r7.returncode, 1)
            self.assertIn("错误[E0003]", r7.stderr)

    def test_official_nursery_built_and_usable(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_dir = Path(tmp)
            out = tmp_dir / "site"
            build_site.build_site(ROOT, out)
            n_dir = out / "nursery"
            self.assertTrue((n_dir / "index.json").is_file())
            self.assertTrue((n_dir / "index.html").is_file())
            self.assertTrue((n_dir / "text_tools-0.1.0.zip").is_file())
            self.assertTrue((n_dir / "num_stats-0.1.0.zip").is_file())

            idx_uri = (n_dir / "index.json").as_uri()
            app = tmp_dir / "user_app"
            (app / "src").mkdir(parents=True)
            (app / "ya.toml").write_text(
                f'[package]\nname = "user_app"\nversion = "0.1.0"\nentry = "src/main.ya"\n\n'
                f'[registry]\nurl = "{idx_uri}"\n\n'
                f'[dependencies]\ntext_tools = "0.1.0"\nnum_stats = "0.1.0"\n',
                encoding="utf-8", newline="\n",
            )
            (app / "src" / "main.ya").write_text(
                "use text_tools\nuse num_stats\n\nfn main() {\n"
                '    print(text_tools.repeat_text("芽", 2))\n'
                '    print(text_tools.quote_each(["甲", "乙"], ","))\n'
                '    print(num_stats.average_int([3, 6, 9]))\n'
                "}\n",
                encoding="utf-8", newline="\n",
            )
            run = _cli("run", cwd=app, env_extra={
                "YA_CACHE": str(tmp_dir / "ucache"),
                "YA_NURSERY": str(tmp_dir / "unursery"),
            })
            self.assertEqual(run.returncode, 0, run.stderr)
            self.assertEqual(run.stdout, "芽芽\n[甲],[乙]\n6.0\n")


if __name__ == "__main__":
    unittest.main()
