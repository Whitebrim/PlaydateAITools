"""Playdate screens as PNG: the console's frame buffer bits and the PBM files pdtools.h writes."""
from pathlib import Path

try:
    from PIL import Image
except ImportError:  # pragma: no cover
    raise SystemExit('Pillow is missing: python -m pip install pillow')

WIDTH, HEIGHT = 400, 240


def from_bits(data: bytes, width=WIDTH, height=HEIGHT, stride=None) -> Image.Image:
    """Packed 1-bit rows, MSB first, 1 = white (the Playdate's frame buffer)."""
    stride = stride or width // 8
    if stride != width // 8:
        data = b''.join(data[y * stride:y * stride + width // 8] for y in range(height))
    return Image.frombytes('1', (width, height), data)


def read_pbm(path) -> Image.Image:
    """P4 (binary) or P1 (text) PBM; in PBM 1 = black."""
    raw = Path(path).read_bytes()
    if raw[:2] == b'P4':
        fields, pos = [], 2
        while len(fields) < 2:
            while raw[pos:pos + 1].isspace():
                pos += 1
            if raw[pos:pos + 1] == b'#':
                pos = raw.index(b'\n', pos) + 1
                continue
            start = pos
            while not raw[pos:pos + 1].isspace():
                pos += 1
            fields.append(int(raw[start:pos]))
        pos += 1
        w, h = fields
        row = (w + 7) // 8
        bits = bytes(b ^ 0xFF for b in raw[pos:pos + row * h])
        return Image.frombytes('1', (w, h), bits)
    return Image.open(path).convert('1')


def save_png(img: Image.Image, out, scale=1):
    out = Path(out)
    out.parent.mkdir(parents=True, exist_ok=True)
    if scale != 1:
        img = img.resize((img.width * scale, img.height * scale), Image.NEAREST)
    img.convert('L').save(out)
    return out


def contact_sheet(paths, out, columns=4, scale=1, labels=True):
    """Puts screenshots side by side (names under each) to look at many at once."""
    from PIL import ImageDraw
    imgs = [(Path(p).stem, read_pbm(p) if str(p).endswith('.pbm') else Image.open(p).convert('1')) for p in paths]
    if not imgs:
        raise SystemExit('no images')
    w, h = imgs[0][1].width * scale, imgs[0][1].height * scale
    label_h = 12 if labels else 0
    rows = (len(imgs) + columns - 1) // columns
    sheet = Image.new('L', (columns * (w + 4), rows * (h + 4 + label_h)), 128)
    draw = ImageDraw.Draw(sheet)
    for i, (name, img) in enumerate(imgs):
        x, y = (i % columns) * (w + 4), (i // columns) * (h + 4 + label_h)
        sheet.paste(img.convert('L').resize((w, h), Image.NEAREST), (x, y))
        if labels:
            draw.text((x + 2, y + h + 1), name, fill=0)
    out = Path(out)
    sheet.save(out)
    return out
