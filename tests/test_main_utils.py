from pathlib import Path

from tg_codex_bridge.main import _extract_local_file_paths


def test_extract_local_file_paths_from_markdown_and_plain_text(tmp_path: Path) -> None:
    image = tmp_path / "desktop shot.png"
    image.write_bytes(b"png")
    pdf = tmp_path / "report.pdf"
    pdf.write_bytes(b"%PDF-1.7")

    encoded_image = str(image).replace(" ", "%20")
    text = (
        f"截图在这里: [desktop]({encoded_image})\n"
        f"另一个文件: {pdf}\n"
        f"引用路径: `{image}`\n"
        f"不存在路径: /tmp/not_exists_123456.txt"
    )

    paths = _extract_local_file_paths(text)
    assert image.resolve() in paths
    assert pdf.resolve() in paths
    assert len(paths) == 2
