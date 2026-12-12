import zipfile

from ins_dengue.io.http import Manifest, is_valid_file


def test_is_valid_file(tmp_path):
    html = tmp_path / "x.xlsx"
    html.write_text("<!DOCTYPE html><html>error</html>")
    assert not is_valid_file(html)
    ok = tmp_path / "y.zip"
    with zipfile.ZipFile(ok, "w") as z:
        z.writestr("a.txt", "hola")
    assert is_valid_file(ok)
    part = tmp_path / "y.zip.part"
    part.write_bytes(ok.read_bytes())
    assert is_valid_file(part, ".zip")
    txt = tmp_path / "oni.txt"
    txt.write_text("SEAS YR TOTAL ANOM")
    assert is_valid_file(txt)
    assert not is_valid_file(tmp_path / "nada.txt")


def test_manifest_roundtrip(tmp_path):
    f = tmp_path / "a.txt"
    f.write_text("abc")
    m = Manifest(tmp_path / "_manifest.json")
    m.record("a", "https://x/a.txt", f)
    m.save()
    again = Manifest(tmp_path / "_manifest.json")
    assert again.entries["a"]["sha256"] == "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad"
