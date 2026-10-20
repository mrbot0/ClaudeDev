"""Collegamenti simbolici e giunzioni: non si seguono mai."""
import os
import stat
from pathlib import Path


def is_link_info(info: os.stat_result) -> bool:
    """Come `is_link`, su un `os.lstat` già fatto (una sola chiamata di sistema per file)."""
    if stat.S_ISLNK(info.st_mode):
        return True
    reparse = getattr(info, "st_file_attributes", 0) & getattr(
        stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400)
    return bool(reparse) and getattr(info, "st_reparse_tag", 0) == getattr(
        stat, "IO_REPARSE_TAG_MOUNT_POINT", 0xA0000003)


def is_link(path: Path) -> bool:
    """Collegamento simbolico o giunzione di Windows (Path.is_junction c'è solo da Python 3.12)."""
    if path.is_symlink():
        return True
    is_junction = getattr(path, "is_junction", None)
    if is_junction is not None:
        return is_junction()
    try:
        info = _lstat(path)
    except OSError:
        return False
    # solo le giunzioni (mount point): i file di OneDrive o deduplicati sono punti di
    # reparse con altri tag e si leggono come file normali
    reparse = getattr(info, "st_file_attributes", 0) & getattr(
        stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400)
    return bool(reparse) and getattr(info, "st_reparse_tag", 0) == getattr(
        stat, "IO_REPARSE_TAG_MOUNT_POINT", 0xA0000003)


def _lstat(path: Path):
    return os.lstat(path)
