import struct
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory

from construct_psg.__main__ import generate


SCHEMA = """\
from construct import Struct, Int8ul, Float32b, Float32l, Float32n, Float64b, Float64l, Float64n

toy = "Toy" / Struct(
    "tag" / Int8ul,
    "big" / Float32b,
    "little" / Float64l,
    "little_single" / Float32l,
    "big_double" / Float64b,
    "native_single" / Float32n,
    "native_double" / Float64n,
)
"""

HARNESS = """\
#include <assert.h>
#include <stdio.h>
#include "Toy.h"

int main(void) {
    // The tag puts every float at an odd offset from an aligned base.
    _Alignas(double) uint8_t input[37];
    _Alignas(double) uint8_t output[37] = {0};
    toy_t parsed = {0};
    assert(sizeof_toy_t(&parsed) == sizeof input);
    if (fread(input, 1, sizeof input, stdin) != sizeof input) return 1;
    parse_toy_t(&parsed, input);
    assert(parsed.tag == 7);
    assert(parsed.big == 1.5f);
    assert(parsed.little == 2.5);
    assert(parsed.little_single == -3.25f);
    assert(parsed.big_double == -123456789.125);
    assert(parsed.native_single == 4.75f);
    assert(parsed.native_double == -6.5);

    serialize_toy_t(&parsed, output);
    fwrite(output, 1, sizeof output, stdout);

    toy_t other = {9, -8.5f, -987654321.25, 0.125f, 7.75, -0.0f, 11.5};
    serialize_toy_t(&other, output);
    fwrite(output, 1, sizeof output, stdout);
    return 0;
}
"""


def pack_toy(tag, big, little, little_single, big_double, native_single, native_double):
    return (
        struct.pack(">Bf", tag, big)
        + struct.pack("<df", little, little_single)
        + struct.pack(">d", big_double)
        + struct.pack("=fd", native_single, native_double)
    )


def test_generated_scalar_floats():
    wire = pack_toy(7, 1.5, 2.5, -3.25, -123456789.125, 4.75, -6.5)
    other = pack_toy(9, -8.5, -987654321.25, 0.125, 7.75, -0.0, 11.5)

    with TemporaryDirectory(dir="/tmp") as directory:
        schema = Path(directory) / "float_fixture.py"
        schema.write_text(SCHEMA)
        generate([
            "-f", str(schema), "-m", "float_fixture", "-i", "toy",
            "-o", directory, "-n", "Toy",
        ])
        (Path(directory) / "main.c").write_text(HARNESS)
        subprocess.run([
            "gcc", "-std=c11", "-O2", "-Wall", "-Werror",
            "-fsanitize=alignment", "-fsanitize-undefined-trap-on-error",
            "-DTOY_PARSER", "-DTOY_SERIALIZER", "-DTOY_SIZEOF",
            "Toy.c", "main.c", "-o", "test_floats",
        ], cwd=directory, check=True)
        result = subprocess.run(
            ["./test_floats"], cwd=directory, check=True, input=wire, stdout=subprocess.PIPE,
        )
        assert result.stdout[:len(wire)] == wire
        assert result.stdout[len(wire):] == other
