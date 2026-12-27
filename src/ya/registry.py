"""简化版包仓库「芽圃」：静态索引（index.json）+ zip 包（v0.8）。

索引格式（纯静态 JSON，可托管在 GitHub Pages / 任意静态服务器 / 本地目录）：

    {
      "packages": {
        "text_tools": {
          "0.1.0": { "url": "text_tools-0.1.0.zip", "sha256": "..." }
        }
      }
    }

设计原则：
- 零第三方依赖，只用标准库 urllib / zipfile / hashlib / tomllib；
- 显式配置索引 URL（`[registry]`、依赖内联 `registry` 或环境变量 `YA_REGISTRY`）才联网，
  不引入隐式后台联网行为；
- 下载包必须做 sha256（若索引提供）校验与 Zip Slip 路径穿越防护，先解压到临时目录
  校验元信息后再移入缓存；本地缓存按来源 URL 标记隔离，支持完全离线复跑。
"""

from __future__ import annotations

import hashlib
import io
import json
import os
import shutil
import tempfile
import tomllib
import urllib.error
import urllib.parse
import urllib.request
import uuid
import zipfile
from pathlib import Path, PurePosixPath
from typing import Any


class RegistryError(Exception):
    """芽圃索引或包拉取失败，由上层转换为 E0004 项目依赖错误。"""

    def __init__(self, message: str, hint: str = "") -> None:
        self.message = message
        self.hint = hint
        super().__init__(message)


def cache_root() -> Path:
    custom = os.environ.get("YA_CACHE", "").strip()
    if custom:
        return Path(custom).expanduser().resolve()
    return Path.home() / ".ya" / "cache"


def _normalize_index_url(index: str) -> str:
    text = index.strip()
    if text.startswith(("http://", "https://", "file://")):
        return text
    local = Path(text).expanduser().resolve()
    if local.is_dir():
        local = local / "index.json"
    return local.as_uri()


def _read_url(url: str, timeout: int = 30) -> bytes:
    try:
        with urllib.request.urlopen(url, timeout=timeout) as resp:
            return resp.read()
    except (urllib.error.URLError, OSError, ValueError) as exc:
        raise RegistryError(
            f"下载失败：{url}（{exc}）",
            "确认网络可以访问该芽圃索引地址；若使用本地包，可改用 { path = ... } 或离线模式。",
        ) from exc


def _load_index(index_url: str) -> dict[str, Any]:
    raw = _read_url(index_url)
    try:
        data = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise RegistryError(
            f"芽圃索引不是合法的 JSON：{index_url}",
            f"检查索引文件内容（{exc}）。",
        ) from exc
    if not isinstance(data, dict) or not isinstance(data.get("packages"), dict):
        raise RegistryError(
            f"芽圃索引缺少 packages 表：{index_url}",
            '索引格式应为 {"packages": {"包名": {"版本": {"url": "...", "sha256": "..."}}}}。',
        )
    return data


def normalize_index_url(index: str) -> str:
    """把索引地址规范化成可比较的形式（本地目录补上 index.json 后转成 file://）。"""
    return _normalize_index_url(index)


def list_versions(index: str, name: str) -> list[str]:
    """列出索引里某个包的全部版本号（原始文本，不排序）。"""
    index_url = _normalize_index_url(index)
    versions = _load_index(index_url)["packages"].get(name)
    if not isinstance(versions, dict):
        return []
    return [v for v in versions if isinstance(v, str)]


def _read_pkg_meta(pkg_root: Path) -> tuple[str, str]:
    toml_path = pkg_root / "ya.toml"
    if not toml_path.is_file():
        raise RegistryError("包目录里没有 ya.toml", "芽语言依赖包根目录必须包含 ya.toml 与 src/ 目录。")
    try:
        data = tomllib.loads(toml_path.read_text(encoding="utf-8"))
    except (UnicodeDecodeError, tomllib.TOMLDecodeError) as exc:
        raise RegistryError(f"包里的 ya.toml 不合法：{exc}", "修复依赖包内的 ya.toml 配置。") from exc
    pkg = data.get("package") or {}
    return str(pkg.get("name", "")), str(pkg.get("version", ""))


def try_cached(name: str, version: str, index_url: str) -> Path | None:
    """若本地缓存存在同名同版本且来源索引一致的包则返回其目录，否则返回 None。"""
    pkg_dir = cache_root() / name / version
    origin_file = pkg_dir / ".ya_origin"
    if not (pkg_dir / "ya.toml").is_file() or not origin_file.is_file():
        return None
    try:
        if origin_file.read_text(encoding="utf-8").strip() != index_url:
            return None
        pkg_name, pkg_ver = _read_pkg_meta(pkg_dir)
    except (OSError, RegistryError):
        return None
    if pkg_name == name and pkg_ver == version:
        return pkg_dir.resolve()
    return None


def _safe_extract(data: bytes, dest: Path) -> None:
    try:
        zf = zipfile.ZipFile(io.BytesIO(data))
    except zipfile.BadZipFile as exc:
        raise RegistryError("下载的文件不是有效的 zip 压缩包", "确认芽圃索引中的 url 指向正确的包压缩文件。") from exc

    with zf:
        for info in zf.infolist():
            name = info.filename.replace("\\", "/")
            pure = PurePosixPath(name)
            if (pure.is_absolute() or ".." in pure.parts
                    or (len(name) >= 2 and name[1] == ":") or name.startswith("~")):
                raise RegistryError(
                    f"压缩包内含有不安全的文件路径：{info.filename}",
                    "为保护本地文件安全，拒绝解压包含 .. 或绝对路径的包；请通知包作者重新打包。",
                )
        dest.mkdir(parents=True, exist_ok=True)
        zf.extractall(dest)


def fetch_package(index: str, name: str, version: str) -> Path:
    """从静态芽圃索引拉取指定精确版本包，校验后放入本地缓存并返回缓存目录。"""
    index_url = _normalize_index_url(index)
    index_data = _load_index(index_url)
    packages = index_data["packages"]
    versions = packages.get(name)
    if not isinstance(versions, dict) or version not in versions:
        avail = "、".join(sorted(versions.keys())) if isinstance(versions, dict) and versions else "（该包暂未收录任何版本）"
        raise RegistryError(
            f"芽圃索引里找不到依赖「{name}」的版本 {version}（{index_url}）",
            f"该包在索引中的可用版本：{avail}。请修改 ya.toml 里的版本号。",
        )
    entry = versions[version]
    if not isinstance(entry, dict) or not isinstance(entry.get("url"), str):
        raise RegistryError(f"芽圃索引中 {name} {version} 缺少 url 字段", "检查 index.json 中该版本条目格式。")

    zip_url = urllib.parse.urljoin(index_url, entry["url"])
    data = _read_url(zip_url)
    expected_sha = entry.get("sha256")
    digest = hashlib.sha256(data).hexdigest()
    if isinstance(expected_sha, str) and expected_sha.strip():
        if digest.lower() != expected_sha.strip().lower():
            raise RegistryError(
                f"依赖「{name}」{version} 下载包校验失败（sha256 不匹配）",
                f"期望 {expected_sha.strip().lower()}，实际 {digest}；索引或压缩包可能被改动，请重新下载。",
            )

    c_root = cache_root()
    c_root.mkdir(parents=True, exist_ok=True)
    tmp_dir = Path(tempfile.mkdtemp(prefix=".fetch-", dir=c_root))
    try:
        _safe_extract(data, tmp_dir)
        pkg_root = tmp_dir
        # 兼容 zip 内多套了一层单目录的打包方式
        if not (pkg_root / "ya.toml").is_file():
            subdirs = [p for p in tmp_dir.iterdir() if p.is_dir() and (p / "ya.toml").is_file()]
            if len(subdirs) == 1:
                pkg_root = subdirs[0]
        meta_name, meta_ver = _read_pkg_meta(pkg_root)
        if meta_name != name:
            raise RegistryError(
                f"下载包里的包名是「{meta_name}」，但 ya.toml 里写的是「{name}」",
                f"把依赖名改成 {meta_name}，或换一个包名一致的依赖。",
            )
        if meta_ver != version:
            raise RegistryError(
                f"下载包里的版本是 {meta_ver}，但 ya.toml 里声明的是 {version}",
                f'把 ya.toml 里的版本改成 "{meta_ver}"。',
            )

        dest = c_root / name / version
        if dest.exists():
            shutil.rmtree(dest)
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copytree(pkg_root, dest)
        (dest / ".ya_origin").write_text(index_url + "\n", encoding="utf-8", newline="\n")
        return dest.resolve()
    finally:
        shutil.rmtree(tmp_dir, ignore_errors=True)


def pack_project(project_root: Path, out_dir: Path | None = None) -> tuple[Path, str]:
    """把项目打包为 <name>-<version>.zip（根目录含 ya.toml 与 src/*.ya），返回 (zip 路径, sha256)。"""
    root = project_root.resolve()
    toml_path = root / "ya.toml"
    if not toml_path.is_file():
        raise RegistryError(f"目录 {project_root} 里没有 ya.toml，无法打包", "在项目根目录运行 ya pack。")
    try:
        data = tomllib.loads(toml_path.read_text(encoding="utf-8"))
    except (UnicodeDecodeError, tomllib.TOMLDecodeError) as exc:
        raise RegistryError(f"ya.toml 解析失败：{exc}", "先修复 ya.toml 的 TOML 格式。") from exc
    pkg = data.get("package") or {}
    name, version = str(pkg.get("name", "")), str(pkg.get("version", "0.1.0"))
    if not name:
        raise RegistryError("ya.toml 缺少 [package] name，无法打包", '在 [package] 里写 name = "my-pkg"。')
    src_dir = root / "src"
    if not src_dir.is_dir():
        raise RegistryError(f"项目里没有 src 目录：{root}", "使用 ya new 项目名 生成标准项目结构后再打包。")

    files: list[tuple[Path, str]] = [(toml_path, "ya.toml")]
    for f in sorted(src_dir.rglob("*.ya")):
        if "__pycache__" in f.parts or f.name.startswith(".tmp"):
            continue
        files.append((f, f.relative_to(root).as_posix()))
    readme = root / "README.md"
    if readme.is_file():
        files.append((readme, "README.md"))

    dest_dir = (out_dir or (root / "dist" / "pkg")).resolve()
    dest_dir.mkdir(parents=True, exist_ok=True)
    zip_path = dest_dir / f"{name}-{version}.zip"
    with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for src_path, arcname in files:
            zf.write(src_path, arcname)
    digest = hashlib.sha256(zip_path.read_bytes()).hexdigest()
    return zip_path, digest


def write_to_index(zip_path: Path, index_dir: Path, digest: str | None = None) -> Path:
    """把 zip 复制进静态芽圃目录，并更新其中的 index.json（合并已有条目），返回 index.json 路径。"""
    digest = digest or hashlib.sha256(zip_path.read_bytes()).hexdigest()
    index_dir = index_dir.resolve()
    index_dir.mkdir(parents=True, exist_ok=True)
    target_zip = index_dir / zip_path.name
    if zip_path.resolve() != target_zip.resolve():
        shutil.copy2(zip_path, target_zip)

    idx_path = index_dir / "index.json"
    data: dict[str, Any] = {"packages": {}}
    if idx_path.is_file():
        try:
            loaded = json.loads(idx_path.read_text(encoding="utf-8"))
            if isinstance(loaded, dict) and isinstance(loaded.get("packages"), dict):
                data = loaded
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise RegistryError(f"已有索引 {idx_path} 不是合法 JSON：{exc}", "先修复或备份现有 index.json。") from exc

    # 从 zip 内 ya.toml 读取包名与版本
    with zipfile.ZipFile(zip_path) as zf:
        meta_bytes = zf.read("ya.toml") if "ya.toml" in zf.namelist() else None
        if meta_bytes is None:
            # 若多套了一层目录则找到 ya.toml
            candidates = [n for n in zf.namelist() if n.endswith("/ya.toml")]
            if not candidates:
                raise RegistryError(f"压缩包 {zip_path.name} 内没有 ya.toml", "请用 ya pack 生成标准包。")
            meta_bytes = zf.read(candidates[0])
    meta = tomllib.loads(meta_bytes.decode("utf-8")).get("package", {})
    name, version = str(meta.get("name", "")), str(meta.get("version", ""))
    data["packages"].setdefault(name, {})[version] = {
        "url": target_zip.name,
        "sha256": digest,
    }
    idx_path.write_text(
        json.dumps(data, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8", newline="\n",
    )
    return idx_path
