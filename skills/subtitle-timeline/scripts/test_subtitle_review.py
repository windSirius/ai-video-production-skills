"""Synthetic offline reader fixtures. No project or microphone access."""
import base64
import tempfile
import unittest
import wave
from pathlib import Path
from urllib.parse import quote

from subtitle_review import build


class ReaderTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.srt = self.root / "in.srt"
        self.output = self.root / "reader" / "index.html"
        self.audio = self.root / 'sample #1 音频.wav'
        with wave.open(str(self.audio), 'wb') as handle:
            handle.setparams((1, 2, 48000, 0, 'NONE', ''))
            handle.writeframes(bytes(48000*2*3))
        self.srt.write_text(
            "1\n00:00:00,000 --> 00:00:01,000\n开场\n第二行\n\n"
            "2\n00:00:01,200 --> 00:00:02,000\n</span><script>alert('x')</script>",
            encoding="utf-8-sig")

    def test_relative_link_and_safe_text(self):
        build(self.srt, self.audio, self.output, title='</h1><img src=x>')
        page = self.output.read_text()
        self.assertNotIn(str(self.root), page)
        self.assertIn('src="../' + quote(self.audio.name) + '"', page)
        self.assertIn("开场\n第二行", page)
        self.assertIn('&lt;script&gt;', page)
        self.assertNotIn('<img src=x>', page)
        self.assertEqual(page.count('<script>'), 1)
        self.assertNotIn('innerHTML', page)
        self.assertIn('data-start="1200" data-end="2000"', page)
        with self.assertRaises(FileExistsError):
            build(self.srt, self.audio, self.output)
        self.assertEqual(page, self.output.read_text())

    def test_single_page_matches_entire_wav(self):
        build(self.srt, self.audio, self.output, embed=True)
        page = self.output.read_text()
        self.assertNotIn(self.audio.name, page)
        payload = page.split('src="data:audio/wav;base64,')[1].split('"', 1)[0]
        self.assertEqual(base64.b64decode(payload, validate=True), self.audio.read_bytes())

    def test_invalid_cues_do_not_create_html(self):
        original = self.srt.read_text(encoding="utf-8-sig")
        for text in ('', original.replace('01,200','00,500'), original.replace('\n2\n','\n4\n')):
            self.srt.write_text(text)
            with self.assertRaises(ValueError):
                build(self.srt, self.audio, self.output)
            self.assertFalse(self.output.exists())


if __name__ == '__main__':
    unittest.main()
