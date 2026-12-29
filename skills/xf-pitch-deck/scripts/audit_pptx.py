"""检查 PPTX 当前页内直接引用的图片。只读取压缩包，不联网。"""

import argparse
import posixpath
import sys
from urllib.parse import unquote, urlsplit
from xml.etree import ElementTree as ET
from zipfile import BadZipFile, ZipFile
from zlib import error as CompressionError


def local(name):
    return name.rsplit("}", 1)[-1]


def relationships(archive, owner):
    folder, filename = posixpath.split(owner)
    path = posixpath.join(folder, "_rels", filename + ".rels")
    try:
        raw = archive.read(path)
    except KeyError:
        return {}
    table = {}
    for rel in ET.fromstring(raw):
        key = rel.attrib["Id"]
        if key in table:
            raise ValueError("重复的关系 ID")
        table[key] = rel.attrib
    return table


def resolve(owner, rel, kind):
    if not rel or not rel["Type"].endswith("/" + kind):
        raise ValueError("缺少或错误的引用关系")
    url = urlsplit(rel["Target"])
    if rel.get("TargetMode") == "External" or url.scheme or url.netloc:
        raise ValueError("外链资源")
    path = posixpath.normpath(posixpath.join(posixpath.dirname(owner), unquote(url.path)))
    if path.startswith("../") or "\\" in path:
        raise ValueError("资源路径异常")
    return path.lstrip("/")


def check_image(archive, path):
    try:
        data = archive.read(path)
    except KeyError as exc:
        raise ValueError("缺少图片文件") from exc
    if not data:
        raise ValueError("图片为空")
    ext = posixpath.splitext(path)[1].lower()
    if ext == ".svg":
        if local(ET.fromstring(data).tag) != "svg":
            raise ValueError("无效 SVG")
    elif ext == ".png":
        if not data.startswith(b"\x89PNG\r\n\x1a\n") or b"IEND" not in data[-12:]:
            raise ValueError("无效 PNG")
    elif ext in (".jpg", ".jpeg"):
        if not data.startswith(b"\xff\xd8") or b"\xff\xd9" not in data:
            raise ValueError("无效 JPEG")


def slide_images(archive, owner, checked):
    slide = ET.fromstring(archive.read(owner))
    if local(slide.tag) != "sld":
        raise ValueError("目标不是幻灯片")
    rels = relationships(archive, owner)
    images = set()
    for node in slide.iter():
        if local(node.tag) not in ("blip", "svgBlip", "imagedata"):
            continue
        refs = {local(k): v for k, v in node.attrib.items() if k.startswith("{")}
        if "link" in refs:
            raise ValueError("图片使用外链")
        key = refs.get("embed") or refs.get("id")
        if not key:
            raise ValueError("图片缺少关系 ID")
        path = resolve(owner, rels.get(key), "image")
        if path not in checked:
            check_image(archive, path)
            checked.add(path)
        images.add(path)
    return images


def audit(archive, required):
    owner = "ppt/presentation.xml"
    rels = relationships(archive, owner)
    root = ET.fromstring(archive.read(owner))
    slides = root.findall("./{*}sldIdLst/{*}sldId")
    if not slides:
        raise ValueError("未找到幻灯片顺序")
    checked = set()
    errors = []
    if any(n < 1 or n > len(slides) for n in required):
        errors.append("指定页码超出范围")
    for number, ref in enumerate(slides, 1):
        try:
            key = next((v for k, v in ref.attrib.items() if k.endswith("}id")), None)
            path = resolve(owner, rels.get(key), "slide")
            images = slide_images(archive, path, checked)
            if number in required and not images:
                raise ValueError("未嵌入图片")
        except ValueError as exc:
            errors.append(f"第 {number} 页 · {exc}")
        except (KeyError, ET.ParseError, BadZipFile):
            errors.append(f"第 {number} 页 · 页文件、图片或关系文件损坏或缺失")
    for error in errors:
        print(error, file=sys.stderr)
    print(f"共 {len(slides)} 页，已核对 {len(checked)} 个独立图片资源，发现 {len(errors)} 项问题。")
    return int(bool(errors))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("deck")
    parser.add_argument("--require-images", nargs="+", type=int, default=[], metavar="PAGE")
    args = parser.parse_args()
    try:
        with ZipFile(args.deck) as archive:
            return audit(archive, set(args.require_images))
    except (OSError, BadZipFile, KeyError, ET.ParseError, ValueError, RuntimeError, CompressionError):
        print("无法读取演示文稿，请检查文件、包结构与放映顺序。", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
