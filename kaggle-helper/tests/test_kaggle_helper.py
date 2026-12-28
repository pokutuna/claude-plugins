"""python3 -m unittest discover -s kaggle-helper/tests"""

import base64
import lzma
import pathlib
import sys
import unittest

SKILLS = pathlib.Path(__file__).resolve().parent.parent / "skills"
sys.dont_write_bytecode = True
sys.path.insert(0, str(SKILLS / "kaggle-audit" / "scripts"))
sys.path.insert(0, str(SKILLS / "kaggle-fetch" / "scripts"))
import fetch  # noqa: E402
import scan  # noqa: E402

# 圧縮しても base64 の文字だけにならない、十分に長いソース
SOURCE = "import subprocess\nsubprocess.run(['x'])\n" + "".join(
    f"value_{i} = {i * 7919}\n" for i in range(100)
)
LANGS = {"py", "c", "all", "text", "cell"}


def b85_xz(text: str) -> str:
    return base64.b85encode(lzma.compress(text.encode())).decode()


def found_in_unpacked(code: str) -> list[scan.Hit]:
    return [
        h
        for h in scan.scan_source(code, LANGS, "c")
        if h.category == "process" and "(展開)" in h.where
    ]


class ScanBase85Test(unittest.TestCase):
    def test_literal_argument(self):
        code = f'src = lzma.decompress(base64.b85decode("{b85_xz(SOURCE)}"))\n'
        self.assertTrue(found_in_unpacked(code))

    def test_wrapped_and_concatenated(self):
        blob = b85_xz(SOURCE)
        parts = [blob[i : i + 76] for i in range(0, len(blob), 76)]
        wrapped = 'A = """\n' + "\n".join(parts) + '\n"""\n'
        concatenated = "A = (\n" + "\n".join(f'    "{p}"' for p in parts) + "\n)\n"
        self.assertTrue(found_in_unpacked(wrapped))
        self.assertTrue(found_in_unpacked(concatenated))

    def test_nested(self):
        inner = f'x = b85decode("{b85_xz(SOURCE)}")\n'
        code = f'y = b85decode("{b85_xz(inner)}")\n'
        self.assertTrue(found_in_unpacked(code))

    def test_base64_is_not_read_as_base85(self):
        blob = base64.b64encode(lzma.compress(SOURCE.encode())).decode()
        hits = [h for h in scan.scan_source(f'a = "{blob}"\n', LANGS, "c")]
        self.assertEqual(1, sum("埋め込み" in h.text for h in hits))
        self.assertFalse(any("base85" in h.text for h in hits))
        self.assertTrue(found_in_unpacked(f'a = "{blob}"\n'))

    def test_separator_line_is_ignored(self):
        self.assertEqual([], scan.scan_source(f'print("{"#" * 300}")\n', LANGS, "c"))


class CheckUrlTest(unittest.TestCase):
    def page(self, url: str) -> str:
        return f"# title\n\nURL: {url}\n\n---\n"

    def test_expected_page(self):
        url = "https://www.kaggle.com/competitions/a/discussion/12?sort=votes"
        fetch.check_url(self.page(url), "/discussion/12")
        url = "https://www.kaggle.com/code/User/nb/comments"
        fetch.check_url(self.page(url), "/code/user/nb/comments")

    def test_other_page(self):
        for url in (
            "https://www.kaggle.com/competitions/b/discussion/13",
            "https://www.kaggle.com/competitions/b/discussion/112",
        ):
            with self.assertRaises(RuntimeError):
                fetch.check_url(self.page(url), "/discussion/12")


if __name__ == "__main__":
    unittest.main()
