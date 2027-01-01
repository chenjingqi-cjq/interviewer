"""Office ZIP（DOCX/XLSX）解压预算检查，拦住压缩炸弹。"""

from __future__ import annotations

import io
import zipfile


class ArchiveTooLarge(ValueError):
    pass


def validate_office_archive(
    data: bytes,
    *,
    max_entries: int = 5000,
    max_total: int = 80 * 1024 * 1024,
    max_member: int = 30 * 1024 * 1024,
    max_ratio: int = 120,
    ratio_floor: int = 2 * 1024 * 1024,
) -> None:
    """在交给 XML/Document 解析器前检查 ZIP 目录，不解压内容。"""
    try:
        archive = zipfile.ZipFile(io.BytesIO(data))
    except (zipfile.BadZipFile, OSError) as exc:
        raise ArchiveTooLarge("文件压缩结构无效") from exc
    with archive:
        infos = archive.infolist()
        if len(infos) > max_entries:
            raise ArchiveTooLarge("文件内部条目过多，无法安全解析")
        total = 0
        for info in infos:
            size = int(info.file_size or 0)
            compressed = max(1, int(info.compress_size or 0))
            if size > max_member:
                raise ArchiveTooLarge("文件解压后单个条目过大，无法安全解析")
            if size >= ratio_floor and size / compressed > max_ratio:
                raise ArchiveTooLarge("文件压缩比异常，无法安全解析")
            total += size
            if total > max_total:
                raise ArchiveTooLarge("文件解压后总体积过大，无法安全解析")
