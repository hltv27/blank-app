"""Um Reel por dia a partir de um produto recente.
Uso:  python3 -m affiliate_bot.reel            (gera e publica)
      python3 -m affiliate_bot.reel --preview  (so gera o video)
"""
import datetime
import io
import json
import logging
import math
import random
import struct
import subprocess
import sys
import time
import urllib.request
import wave
from pathlib import Path

import requests
from PIL import Image, ImageDraw, ImageFilter

from affiliate_bot.config import Config
from affiliate_bot.database import init_db, get_cached_products, was_posted, record_post
from affiliate_bot.generators.image import _get_font, _wrap_text, NICHE_COLORS, DEFAULT_COLORS
from affiliate_bot.publishers import instagram, website

logger = logging.getLogger("affiliate_bot.reel")

W, H, FPS, SECONDS = 1080, 1920, 30, 8
NICHES = ["tech_gadgets", "home_smart", "fitness_health", "fashion_accessories"]


def pick_product() -> dict:
    day = datetime.date.today().toordinal()
    for i in range(len(NICHES)):
        for p in get_cached_products(NICHES[(day + i) % len(NICHES)], max_age_hours=72):
            if not was_posted(p["product_id"], "reel", days=365):
                return p
    raise RuntimeError("sem produtos recentes por usar em Reel")


def download_image(url: str) -> Image.Image:
    response = requests.get(instagram._image_url({"image_url": url}), timeout=20)
    response.raise_for_status()
    return Image.open(io.BytesIO(response.content)).convert("RGB")


def usd_rate():
    """Cambio EUR->USD do BCE (api.frankfurter.dev). Sem resposta, o Reel fica so em euros."""
    try:
        response = requests.get("https://api.frankfurter.dev/v1/latest?base=EUR&symbols=USD", timeout=10)
        response.raise_for_status()
        return float(response.json()["rates"]["USD"])
    except Exception as e:
        logger.warning("Cambio indisponivel: %s", e)
        return None


def make_music(path: Path, seed: int) -> Path:
    """Batida original gerada por codigo (120 BPM): sem ficheiros nem direitos de terceiros."""
    rate, beat = 44100, 0.5
    total = rate * SECONDS
    mix = [0.0] * total
    noise = random.Random(seed)

    def add(start, length, wave_at):
        first = int(start * rate)
        for i in range(min(int(length * rate), total - first)):
            mix[first + i] += wave_at(i / rate)

    def tone(freq, volume, decay):
        return lambda t: volume * math.sin(2 * math.pi * freq * t) * math.exp(-decay * t) * min(1.0, t * 200)

    base = 220.0 * 2 ** (seed % 5 / 12)
    chords = [(0, 3, 7), (-4, 0, 3), (-9, -5, -2), (-2, 2, 5)]
    for n in range(int(SECONDS / beat)):
        now = n * beat
        chord = [base * 2 ** (step / 12) for step in chords[(n // 4) % len(chords)]]
        add(now, 0.3, lambda t: 0.8 * math.sin(2 * math.pi * (45 * t + 4 * (1 - math.exp(-25 * t)))) * math.exp(-12 * t))
        add(now + beat / 2, 0.06, lambda t: 0.16 * noise.uniform(-1, 1) * math.exp(-70 * t))
        if n % 2:
            add(now, 0.15, lambda t: 0.3 * noise.uniform(-1, 1) * math.exp(-28 * t))
        add(now + beat / 2, 0.25, tone(chord[0] / 4, 0.35, 8))
        for k in range(2):
            add(now + k * beat / 2, 0.22, tone(chord[(n * 2 + k) % 3] * 2, 0.14, 11))
        for freq in chord:
            add(now, beat, tone(freq, 0.05, 1.5))

    peak = max(abs(v) for v in mix) or 1.0
    frames = bytearray()
    for i, v in enumerate(mix):
        fade = min(1.0, (total - i) / (rate * 0.4))
        frames += struct.pack("<h", int(v / peak * 0.8 * fade * 32767))
    with wave.open(str(path), "wb") as out:
        out.setnchannels(1)
        out.setsampwidth(2)
        out.setframerate(rate)
        out.writeframes(bytes(frames))
    return path


def _centered(draw, y, text, font, fill):
    draw.text((W // 2, y), text, font=font, fill=fill, anchor="ma")


def render(product: dict, photo: Image.Image, out: Path) -> Path:
    colors = NICHE_COLORS.get(product.get("niche"), DEFAULT_COLORS)
    accent = colors["accent"]

    background = photo.resize((H, H)).crop(((H - W) // 2, 0, (H + W) // 2, H))
    background = background.filter(ImageFilter.GaussianBlur(40))
    background = Image.blend(background, Image.new("RGB", (W, H), colors["bg"]), 0.75)

    draw = ImageDraw.Draw(background)
    discount = int(product.get("discount_percent") or 0)
    hook = f"{discount}% OFF" if discount >= 10 else "TODAY'S FIND"
    _centered(draw, 160, hook, _get_font(130, True), accent)

    title_font = _get_font(50, True)
    for n, line in enumerate(_wrap_text(product["title"], title_font, W - 140)[:3]):
        _centered(draw, 1180 + n * 62, line, title_font, (255, 255, 255))
    price = float(product["price"])
    _centered(draw, 1375, f"\u20ac{price:.2f}", _get_font(92, True), (255, 255, 255))
    rate = usd_rate()
    if rate:
        _centered(draw, 1478, f"\u2248 ${price * rate:.2f}", _get_font(50), (210, 210, 210))
    _centered(draw, 1550, "LINK IN BIO", _get_font(62, True), accent)
    _centered(draw, 1632, "#ad  affiliate link  \u00b7  price may change", _get_font(32), (200, 200, 200))

    side = 820
    scale = side / max(photo.size)
    photo = photo.resize((round(photo.width * scale), round(photo.height * scale)), Image.LANCZOS)
    square = Image.new("RGB", (side, side), (255, 255, 255))
    square.paste(photo, ((side - photo.width) // 2, (side - photo.height) // 2))

    out.parent.mkdir(parents=True, exist_ok=True)
    music = make_music(out.with_suffix(".wav"), datetime.date.today().toordinal())
    ffmpeg = subprocess.Popen(
        ["ffmpeg", "-y", "-loglevel", "error",
         "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{W}x{H}", "-r", str(FPS), "-i", "-",
         "-i", str(music),
         "-c:v", "libx264", "-preset", "veryfast", "-crf", "21", "-pix_fmt", "yuv420p",
         "-c:a", "aac", "-b:a", "128k", "-ar", "48000", "-ac", "2", "-shortest", "-movflags", "+faststart", str(out)],
        stdin=subprocess.PIPE)
    total = FPS * SECONDS
    for i in range(total):
        size = round(side * (1 + 0.08 * i / total))
        zoomed = square.resize((size, size), Image.BILINEAR)
        cut = (size - side) // 2
        frame = background.copy()
        frame.paste(zoomed.crop((cut, cut, cut + side, cut + side)), ((W - side) // 2, 325))
        ffmpeg.stdin.write(frame.tobytes())
    ffmpeg.stdin.close()
    code = ffmpeg.wait()
    music.unlink(missing_ok=True)
    if code != 0:
        raise RuntimeError("o ffmpeg falhou")
    return out


def publish(product: dict, video: Path) -> str:
    caption = (f"{product['title']}\n\n\U0001F449 Link in bio\n\n"
               f"#ad #affiliate #aliexpress #deals #gadgets")[:2200]
    account = instagram._account_id()
    session = instagram._call("POST", f"{account}/media", {
        "media_type": "REELS", "upload_type": "resumable",
        "caption": caption, "share_to_feed": "true",
    })

    data = video.read_bytes()
    request = urllib.request.Request(session["uri"], data=data, method="POST", headers={
        "Authorization": "OAuth " + instagram._setting("INSTAGRAM_ACCESS_TOKEN"),
        "offset": "0",
        "file_size": str(len(data)),
        "Content-Type": "application/octet-stream",
    })
    with urllib.request.urlopen(request, timeout=300) as response:
        result = json.load(response)
    if not result.get("success"):
        raise RuntimeError(f"envio do video recusado: {result}")

    for _ in range(40):
        status = instagram._call("GET", session["id"], {"fields": "status_code"}).get("status_code")
        if status == "FINISHED":
            break
        if status in ("ERROR", "EXPIRED"):
            raise RuntimeError(f"contentor com estado {status}")
        time.sleep(10)
    else:
        raise RuntimeError("o video nao ficou pronto a tempo")

    return instagram._call("POST", f"{account}/media_publish", {"creation_id": session["id"]})["id"]


def main() -> int:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(name)s: %(message)s")
    init_db()
    try:
        product = pick_product()
        video = render(product, download_image(product["image_url"]),
                       Path(Config.IMAGES_DIR) / f"reel_{product['product_id']}.mp4")
        logger.info("Video gerado: %s", video)
        if "--preview" in sys.argv:
            return 0
        media = publish(product, video)
    except Exception as e:
        logger.error("Reel falhou: %s", e)
        return 1
    record_post(product["product_id"], "reel")
    logger.info("Reel publicado: %s (produto %s)", media, product["product_id"])
    website.publish(product, "", "", platform="instagram")
    video.unlink(missing_ok=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
