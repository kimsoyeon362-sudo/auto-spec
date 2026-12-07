"""로고 마크(app.py의 LOGO_SVG)와 같은 모양으로 파비콘 PNG를 만듭니다.

실행: python assets/make_favicon.py  → assets/favicon.png (256x256)
로고 모양을 바꾸면 app.py의 LOGO_SVG와 이 파일을 함께 고친 뒤 다시 실행하세요.
"""
from pathlib import Path

from PIL import Image, ImageDraw

SIZE = 256
SCALE = SIZE / 32  # SVG viewBox 0 0 32 32 기준
CHARCOAL = (24, 24, 27)      # #18181B
ROSE = (225, 29, 72)         # #E11D48


def blend(alpha: float) -> tuple[int, int, int]:
    """흰색을 alpha 만큼 겹친 색 (SVG의 fill-opacity와 같은 결과)."""
    return tuple(round(255 * alpha + c * (1 - alpha)) for c in CHARCOAL)


def s(v: float) -> int:
    return round(v * SCALE)


def main() -> None:
    image = Image.new("RGBA", (SIZE, SIZE), (0, 0, 0, 0))
    draw = ImageDraw.Draw(image)
    draw.rounded_rectangle((0, 0, SIZE - 1, SIZE - 1), radius=s(8), fill=CHARCOAL)
    # 세 줄: 긴 공고를 짧은 줄로 정리한다는 뜻 (점점 짧고 흐려짐)
    for x, y, w, alpha in ((8, 9, 16, 1.0), (8, 14.5, 11, 0.75), (8, 20, 7, 0.5)):
        draw.rounded_rectangle((s(x), s(y), s(x + w), s(y + 3)), radius=s(1.5), fill=blend(alpha))
    # 빨간 점: 마감
    cx, cy, r = s(22.5), s(21.5), s(2.6)
    draw.ellipse((cx - r, cy - r, cx + r, cy + r), fill=ROSE)
    out = Path(__file__).with_name("favicon.png")
    image.save(out)
    print("saved", out)


if __name__ == "__main__":
    main()
