"""poundsad_client.py must stay a verbatim copy of a released PoundSad import_client.py."""

import hashlib
import unittest
from pathlib import Path

CLIENT = Path(__file__).resolve().parent.parent / "nagare_host" / "poundsad_client.py"
HEADER_END = "# SOFTWARE.\n"  # last line of the MIT notice we prepend

# sha256 of soundboard/import_client.py in each PoundSad release we have copied and checked.
# Updating the copy: replace everything below the header with the new upstream file, read the
# diff, then add its hash here.
UPSTREAM = {
    "fa5453e4a4bbd157ba50c0378f88ddad2507d839a78332af71a6001a66c36751": "0.2.0",  # same in 0.2.1 and 0.3.0
    "d6964d3ea29f583c043b78ae4603c07cd471214deaed3cef46af8efca2ffa2c6": "0.4.0",
}


class VendoredClientTest(unittest.TestCase):
    def test_body_is_a_released_upstream_file(self):
        text = CLIENT.read_text(encoding="utf-8")
        header, found, body = text.partition(HEADER_END)
        self.assertTrue(found, "the MIT header is missing")
        self.assertIn("Copyright (c) 2026 LeoOme", header)
        digest = hashlib.sha256(body.lstrip("\n").encode("utf-8")).hexdigest()
        self.assertIn(digest, UPSTREAM, "poundsad_client.py differs from every known PoundSad release")
        self.assertIn(f"PoundSad {UPSTREAM[digest]} ", header.splitlines()[0])


if __name__ == "__main__":
    unittest.main()
