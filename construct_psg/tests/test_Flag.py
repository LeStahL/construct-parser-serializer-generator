"""Round-trip a packet through the generated bindings and compiled C code."""

import importlib.util
import os
from pathlib import Path
import shlex
import shutil
import subprocess
import sys
import tempfile
from unittest import TestCase

from construct import Flag, FormatField, Int8ul, Struct


packet = "Packet" / Struct(
    "Enabled" / Flag,
    "Options" / Struct("Visible" / Flag, "Active" / FormatField("<", "?")),
    "Marker" / Int8ul,
)


class TestFlag(TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.output = Path(directory.name)

    def generate(self, *args):
        subprocess.run([
            sys.executable, "-m", "construct_psg", "-f", __file__, "-m", "test_Flag",
            "-i", "packet", "-n", "packet", "-o", str(self.output), *args,
        ], check=True)

    def test_python_binding(self):
        self.generate("-p")
        spec = importlib.util.spec_from_file_location(
            "construct_psg.tests.packet", self.output / "packet.py")
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)

        self.assertIs(module.Packet().enabled, False)
        self.assertIs(module.Options().active, False)
        self.assertEqual(module.Packet.JSONSchema["properties"]["Enabled"]["type"], "boolean")
        self.assertEqual(module.Options.JSONSchema["properties"]["Active"]["type"], "boolean")
        value = module.Packet.parseFromContainer(packet.parse(b"\xff\x00\x02\x2a"))
        self.assertIs(value.enabled, True)
        self.assertIs(value.options.visible, False)
        self.assertIs(value.options.active, True)
        self.assertEqual(packet.build(value.serializeToDict()), b"\x01\x00\x01\x2a")

    def test_c_round_trip(self):
        cc = shlex.split(os.environ.get("CC", "cc"))
        if not shutil.which(cc[0]):
            self.skipTest("A C compiler is required for the round trip")
        self.generate()
        (self.output / "check.c").write_text("""
#include <assert.h>
#include <stddef.h>
#define PACKET_HEADER_ONLY
#define PACKET_SIZEOF
#define PACKET_PARSER
#define PACKET_SERIALIZER
#include "packet.h"

int main(void) {
    for (int i = 0; i < 256; ++i) {
        uint8_t input[] = {i, 255 - i, i, 42};
        uint8_t output[] = {99, 99, 99, 99, 99};
        packet_t p = {0};
        parse_packet_t(&p, input);
        assert(sizeof_packet_t(&p) == 4);
        assert(p.enabled == (i != 0));
        assert(p.options.visible == (i != 255));
        assert(p.options.active == (i != 0));
        assert(p.marker == 42);
        serialize_packet_t(&p, output);
        assert(output[0] == (i != 0) && output[1] == (i != 255));
        assert(output[2] == (i != 0) && output[3] == 42 && output[4] == 99);
    }
    return 0;
}
""")
        executable = self.output / "check.exe"
        subprocess.run([*cc, "-std=c99", "check.c", "-o", str(executable)],
                       cwd=self.output, check=True)
        subprocess.run([str(executable)], check=True)

    def test_shader_fields(self):
        self.generate("-s")
        shader = (self.output / "packet.frag").read_text()
        for field in ("enabled", "visible", "active"):
            self.assertIn(f"bool {field};", shader)
