"""Tests for the PX-41CX's power-off image format (px41/splash.py, #102).

The layout was found in the firmware and checked on a PX-41CX running
0.905: a picture written as display blocks showed upright, with the step
where the first piece ends.
"""

import random

import pytest
from PIL import Image

from px41 import splash
from px41.splash import HEIGHT, WIDTH


def _pixels(seed=1):
    rng = random.Random(seed)
    return bytes(rng.getrandbits(1) for _ in range(WIDTH * HEIGHT))


def _one(x, y):
    pixels = bytearray(WIDTH * HEIGHT)
    pixels[y * WIDTH + x] = 1
    return bytes(pixels)


def _runs(pixels):
    """A run-length image (0.901-0.903), as px41cx-utility writes it."""
    data = bytearray()
    for y in range(HEIGHT):
        row = pixels[y * WIDTH : (y + 1) * WIDTH]
        data.append(row[0])
        run = 1
        for previous, pixel in zip(row, row[1:]):
            if pixel == previous:
                run += 1
            else:
                data.append(run)
                run = 1
        data.append(run)
    return bytes(data) + b"\x00\xfa" * 10


# -- Display blocks ------------------------------------------------------------


def test_the_buffer_holds_eleven_rows_of_125_blocks():
    assert splash.BUFFER_SIZE == 11 * 125 * 3 == 4125


@pytest.mark.parametrize(
    "x, y, at, value",
    [
        (0, 0, 0, 0x80),  # top line, left column: the high bit
        (1, 0, 0, 0x40),  # the right column beside it
        (0, 1, 0, 0x20),  # the next line down
        (1, 3, 0, 0x01),  # the fourth line's right column: the low bit
        (0, 4, 1, 0x80),  # lines 4-7 in the block's second byte
        (0, 11, 2, 0x02),  # the block's last line
        (2, 0, 3, 0x80),  # the next block, two columns over
        (249, 0, 372, 0x40),  # the row's last block
        (0, 12, 375, 0x80),  # the next row of 12 lines
        (0, 120, 3750, 0x80),  # the last row, which has two lines
        (1, 121, 3750, 0x10),
    ],
)
def test_each_pixel_has_its_bit(x, y, at, value):
    buffer = splash.encode_blocks(_one(x, y))
    assert buffer[at] == value
    assert sum(1 for b in buffer if b) == 1


def test_blocks_round_trip():
    pixels = _pixels()
    assert splash.decode_blocks(splash.encode_blocks(pixels)) == pixels


def test_the_buffer_comes_from_three_pieces_of_flash():
    flash = bytearray(0x20000)
    buffer = splash.encode_blocks(_pixels(2))
    for address, payload in splash.block_pieces(buffer):
        flash[address : address + len(payload)] = payload
    assert splash.read_blocks(flash) == buffer
    pieces = splash.block_pieces(buffer)
    assert [(a, len(p)) for a, p in pieces] == [
        (0x1F800, 2046),
        (0x17800, 1704),
        (0x17EA8, 125),
    ]
    # The last row's first byte of each block, which holds its two lines.
    assert pieces[2][1] == buffer[3750::3]


def test_the_first_piece_ends_part_way_through_row_5():
    """The step seen on the calculator: the first piece covers 57 blocks
    (114 columns) of the sixth row of 12 lines."""
    first = splash.FIRST_PIECE[2]
    row, block = divmod(first // 3, 125)
    assert (row, block * 2) == (5, 114)


def test_a_buffer_of_the_wrong_size_is_refused():
    with pytest.raises(splash.SplashError, match="4125 bytes"):
        splash.decode_blocks(bytes(100))
    with pytest.raises(splash.SplashError, match="250 x 122"):
        splash.encode_blocks(bytes(100))


# -- Runs ------------------------------------------------------------------------


def test_runs_decode():
    pixels = _pixels(3)
    assert splash.decode_runs(_runs(pixels)) == pixels


def test_a_row_may_start_dark_or_light():
    pixels = bytearray(WIDTH * HEIGHT)
    pixels[: WIDTH // 2] = b"\x01" * (WIDTH // 2)
    assert splash.decode_runs(_runs(pixels)) == bytes(pixels)


@pytest.mark.parametrize(
    "damage",
    [
        lambda d: b"\x02" + d[1:],  # not a colour
        lambda d: d[:1] + b"\xfb" + d[2:],  # a run past the row's end
        lambda d: d[:100],  # too short
        lambda d: b"\xff" * len(d),  # erased flash
    ],
)
def test_runs_that_do_not_make_an_image_are_none(damage):
    assert splash.decode_runs(damage(_runs(_pixels(4)))) is None


# -- Pictures ----------------------------------------------------------------------


def test_a_picture_of_the_right_size_is_taken_as_it_is():
    pixels = _pixels(5)
    assert splash.from_image(splash.to_image(pixels)) == pixels


def test_a_larger_picture_is_scaled_to_fit_and_centred():
    black = Image.new("L", (WIDTH * 2, HEIGHT), 0)
    pixels = splash.from_image(black)
    # Half the height, centred: light above and below.
    assert not any(pixels[: 25 * WIDTH])
    assert all(pixels[40 * WIDTH : 80 * WIDTH])
    assert not any(pixels[-25 * WIDTH :])


def test_a_transparent_picture_is_light():
    clear = Image.new("RGBA", (WIDTH, HEIGHT), (0, 0, 0, 0))
    assert not any(splash.from_image(clear))


def test_grey_is_dithered():
    grey = Image.new("L", (WIDTH, HEIGHT), 128)
    dark = sum(splash.from_image(grey))
    assert 0.4 < dark / (WIDTH * HEIGHT) < 0.6


def test_a_picture_file_is_loaded(tmp_path):
    pixels = _pixels(6)
    for name in ("p.png", "p.bmp"):
        splash.to_image(pixels).save(tmp_path / name)
        assert splash.load_image(tmp_path / name) == pixels


def test_a_file_that_is_not_a_picture_is_refused(tmp_path):
    path = tmp_path / "notes.png"
    path.write_text("not a picture")
    with pytest.raises(splash.SplashError, match="isn't a picture"):
        splash.load_image(path)
