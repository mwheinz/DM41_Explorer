"""
The PX-41CX's power-off image (GitHub issue #102): the picture it shows
when turned off, if that's enabled in its configuration menu.

The image is 250 x 122 pixels, the display's size. Here it is `pixels`: a
bytes object of WIDTH * HEIGHT bytes, row by row from the top left, 1 for
a dark pixel and 0 for a light one.

Firmware stores it in one of two formats, found in #102 and checked on a
PX-41CX running 0.905:

- From 0.904 on, as raw display blocks, the ST7302/ST7305 controller's
  own layout (BLOCKS). Each 3-byte block holds 12 lines x 2 columns, four
  lines to a byte as 2-bit pairs, the top line in the high bits; in a
  pair the high bit is the left column. A row of 12 lines is 125 blocks,
  and 11 rows cover the 122 lines: 4,125 bytes, which the firmware copies
  into RAM from three stretches of flash (PIECES). The last row has only
  two lines, so the flash holds just the first byte of each of its
  blocks. Any image fits.
- Before (0.901-0.903), run-length encoded at 0x1F800 (RUNS), as
  px41cx-utility's -b still writes it: each row is a colour byte (1 if
  the row starts dark), then run lengths of alternating colours adding up
  to 250. Read here, not written: on 0.904 and later px41cx-utility's
  image breaks the top half and leaves the stock bottom half.

No Tk and no logging, like the rest of px41/: errors are FirmwareError.
Pillow is imported only by from_image() and to_image().
"""

WIDTH = 250
HEIGHT = 122
BLOCK_LINES = 12
BLOCK_SIZE = 3
BLOCKS_PER_ROW = WIDTH // 2  # 125
BLOCK_ROWS = -(-HEIGHT // BLOCK_LINES)  # 11
BUFFER_SIZE = BLOCK_ROWS * BLOCKS_PER_ROW * BLOCK_SIZE  # 4,125

BLOCKS = "blocks"
RUNS = "runs"

# (flash address, buffer offset, length): the three stretches the routine
# at 0x2FB4 (0.905) copies into its RAM buffer. The first two are copied
# whole; the third is the first byte of each block in the last row.
FIRST_PIECE = (0x1F800, 0, 2046)
SECOND_PIECE = (0x17800, 2046, 1704)
LAST_ROW = 0x17EA8
LAST_ROW_OFFSET = (BLOCK_ROWS - 1) * BLOCKS_PER_ROW * BLOCK_SIZE  # 3,750
PIECES = (
    FIRST_PIECE[:1] + FIRST_PIECE[2:],
    SECOND_PIECE[:1] + SECOND_PIECE[2:],
    (LAST_ROW, BLOCKS_PER_ROW),
)  # (address, length) of each, for labelling regions

RUNS_ADDRESS = 0x1F800
RUNS_SIZE = 0x800

# The format each release stores its image in (#102). A version not listed
# here shows no image and can't have one set.
FORMATS = {
    "0.901": RUNS,
    "0.902": RUNS,
    "0.903": RUNS,
    "0.904": BLOCKS,
    "0.905": BLOCKS,
    "0.960": BLOCKS,
}


class SplashError(ValueError):
    """An image that can't be a power-off image."""


def _check(pixels):
    if len(pixels) != WIDTH * HEIGHT:
        raise SplashError(f"A power-off image is {WIDTH} x {HEIGHT} pixels.")


# -- Display blocks (0.904 on) --------------------------------------------------


def encode_blocks(pixels) -> bytes:
    """The BUFFER_SIZE bytes of display blocks that show `pixels`."""
    _check(pixels)
    buffer = bytearray(BUFFER_SIZE)
    for y in range(HEIGHT):
        row, line = divmod(y, BLOCK_LINES)
        byte, pair = divmod(line, 4)
        shift = 6 - 2 * pair
        start = y * WIDTH
        for block in range(BLOCKS_PER_ROW):
            left = pixels[start + 2 * block]
            right = pixels[start + 2 * block + 1]
            bits = (2 if left else 0) | (1 if right else 0)
            if bits:
                at = (row * BLOCKS_PER_ROW + block) * BLOCK_SIZE + byte
                buffer[at] |= bits << shift
    return bytes(buffer)


def decode_blocks(buffer) -> bytes:
    """The pixels that the BUFFER_SIZE bytes of display blocks show."""
    if len(buffer) != BUFFER_SIZE:
        raise SplashError(f"Display blocks for a whole image are {BUFFER_SIZE} bytes.")
    pixels = bytearray(WIDTH * HEIGHT)
    for y in range(HEIGHT):
        row, line = divmod(y, BLOCK_LINES)
        byte, pair = divmod(line, 4)
        shift = 6 - 2 * pair
        start = y * WIDTH
        for block in range(BLOCKS_PER_ROW):
            bits = buffer[(row * BLOCKS_PER_ROW + block) * BLOCK_SIZE + byte] >> shift
            pixels[start + 2 * block] = (bits >> 1) & 1
            pixels[start + 2 * block + 1] = bits & 1
    return bytes(pixels)


def read_blocks(flash) -> bytes:
    """The display-block buffer assembled from the three pieces in
    `flash` (the 128 KB image)."""
    buffer = bytearray(BUFFER_SIZE)
    for address, offset, length in (FIRST_PIECE, SECOND_PIECE):
        buffer[offset : offset + length] = flash[address : address + length]
    for block in range(BLOCKS_PER_ROW):
        buffer[LAST_ROW_OFFSET + block * BLOCK_SIZE] = flash[LAST_ROW + block]
    return bytes(buffer)


def block_pieces(buffer) -> list:
    """(address, bytes) to write so the flash holds `buffer`: the
    reverse of read_blocks(). The last row's unused bytes are dropped."""
    if len(buffer) != BUFFER_SIZE:
        raise SplashError(f"Display blocks for a whole image are {BUFFER_SIZE} bytes.")
    pieces = [
        (address, bytes(buffer[offset : offset + length]))
        for address, offset, length in (FIRST_PIECE, SECOND_PIECE)
    ]
    last = bytes(buffer[LAST_ROW_OFFSET::BLOCK_SIZE])
    pieces.append((LAST_ROW, last))
    return pieces


# -- Runs (0.901-0.903) ---------------------------------------------------------


def decode_runs(data):
    """The pixels of a run-length image (0.901-0.903), or None if `data`
    doesn't start with HEIGHT valid rows."""
    pixels = bytearray()
    at = 0
    for _ in range(HEIGHT):
        if at >= len(data) or data[at] not in (0, 1):
            return None
        colour = data[at]
        at += 1
        width = 0
        while width < WIDTH:
            if at >= len(data) or data[at] == 0 and width:
                return None
            run = data[at]
            at += 1
            pixels += bytes([colour]) * run
            width += run
            colour ^= 1
        if width != WIDTH:
            return None
    return bytes(pixels)


# -- Pictures ---------------------------------------------------------------------


def from_image(image) -> bytes:
    """The pixels of a Pillow image. One of WIDTH x HEIGHT is taken as it
    is; another size is scaled to fit, keeping its shape, and centred on a
    light background. Colour and grey are dithered to black and white;
    transparent parts are light."""
    from PIL import Image, ImageOps

    if image.mode in ("RGBA", "LA", "PA") or "transparency" in image.info:
        rgba = image.convert("RGBA")
        image = Image.new("RGBA", rgba.size, "white")
        image.alpha_composite(rgba)
    if image.mode != "1":
        image = image.convert("L")
    if image.size != (WIDTH, HEIGHT):
        if image.mode == "1":
            image = image.convert("L")
        fitted = ImageOps.contain(image, (WIDTH, HEIGHT), Image.Resampling.LANCZOS)
        image = Image.new("L", (WIDTH, HEIGHT), 255)
        image.paste(
            fitted, ((WIDTH - fitted.width) // 2, (HEIGHT - fitted.height) // 2)
        )
    image = image.convert("1")  # Floyd-Steinberg dithering
    return bytes(0 if value else 1 for value in image.convert("L").tobytes())


def load_image(path) -> bytes:
    """from_image() for the picture file at `path`."""
    from PIL import Image, UnidentifiedImageError

    try:
        with Image.open(path) as image:
            image.load()
            return from_image(image)
    except UnidentifiedImageError:
        raise SplashError("This isn't a picture file Pillow can read.")


def to_image(pixels):
    """`pixels` as a 1-bit Pillow image, dark pixels black."""
    from PIL import Image

    _check(pixels)
    image = Image.new("1", (WIDTH, HEIGHT))
    image.putdata([0 if p else 255 for p in pixels])
    return image
