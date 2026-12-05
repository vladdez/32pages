"""Build the readable HTML from the author's Markdown; no third-party packages."""
from pathlib import Path
import hashlib
import html
import json
import re
import struct
from urllib.parse import quote

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / '32 страницы о моем отце.md'

VIDEO_DIR = ROOT / 'assets/images/chapters/mp4'

def video_size(path):
    """Width and height of the first video track, read from the MP4 boxes (moov/trak/mdia/minf/stbl/stsd)."""
    data = path.read_bytes()
    def boxes(start, end):
        while start + 8 <= end:
            size, kind = struct.unpack('>I4s', data[start:start + 8])
            header = 8
            if size == 1:
                size, header = struct.unpack('>Q', data[start + 8:start + 16])[0], 16
            elif size == 0:
                size = end - start
            if size < header:
                return
            yield kind, start + header, start + size
            start += size
    def find(start, end):
        for kind, body, stop in boxes(start, end):
            if kind in (b'moov', b'trak', b'mdia', b'minf', b'stbl'):
                found = find(body, stop)
                if found:
                    return found
            elif kind == b'stsd' and data[body + 12:body + 16] in (b'avc1', b'avc3', b'hvc1', b'hev1', b'av01', b'vp09'):
                return struct.unpack('>HH', data[body + 16 + 24:body + 16 + 28])
        return None
    return find(0, len(data))

def chapter_image(date, images):
    record = images.get(date, {})
    video = VIDEO_DIR / f'{date}.mp4'
    if video.is_file():
        src = '../assets/images/chapters/mp4/' + quote(video.name)
        label = record.get('alt') or f'Видео к главе «{date}»'
        size = video_size(video)
        dimensions = f' width="{size[0]}" height="{size[1]}"' if size else ''
        # Portrait videos float right and the chapter text wraps around them, like square text wrapping in Word.
        # Landscape videos extend past the text margins to the edges of the page.
        portrait = (' is-portrait' if size[1] > size[0] else ' is-landscape') if size else ''
        # No player controls: book.js plays the video as a silent loop while it is on screen.
        video_tag = f'<video src="{html.escape(src, quote=True)}"{dimensions} aria-label="{html.escape(label, quote=True)}" muted loop playsinline preload="metadata"></video>'
        # The generator's watermark sits in the bottom-right corner and scales with the shorter side
        # (about 22% of it wide, 7% high). A soft blur covers that corner, and a dark shade along the
        # bottom edge, about 22% of the shorter side tall, lies over it like a video player's control bar.
        cover = ''
        if size:
            short = min(size)
            blur_style = f'--mark-w:{0.34 * short / size[0] * 100:.2f}%;--mark-h:{0.13 * short / size[1] * 100:.2f}%'
            cover = (f'<span class="video-mark-blur" style="{blur_style}" aria-hidden="true"></span>'
                     f'<span class="video-mark-cover" style="--shade-h:{0.22 * short / size[1] * 100:.2f}%" aria-hidden="true"></span>')
        visual = f'<span class="video-frame">{video_tag}{cover}</span>'
        caption = record.get('caption', '')
        if caption:
            visual += f'<figcaption>{html.escape(caption)}</figcaption>'
        return f'          <figure class="chapter-image{portrait}" data-chapter="{html.escape(date, quote=True)}">{visual}</figure>'
    filename = record.get('file', '')
    directory = (ROOT / 'assets/images/chapters').resolve()
    candidate = (directory / filename).resolve()
    if filename and (not candidate.is_relative_to(directory) or candidate.suffix.lower() not in ('.jpg', '.jpeg', '.png', '.webp', '.avif')):
        raise ValueError(f'Недопустимый файл изображения для главы {date}: {filename}')
    has_image = bool(filename and candidate.is_file())
    if has_image:
        src = '../assets/images/chapters/' + quote(filename, safe='/')
        alt = record.get('alt') or f'Фотография к главе «{date}»'
        visual = f'<img src="{html.escape(src, quote=True)}" alt="{html.escape(alt, quote=True)}" loading="lazy" decoding="async">'
        caption = record.get('caption', '')
        if caption:
            visual += f'<figcaption>{html.escape(caption)}</figcaption>'
    else:
        visual = '<span class="chapter-image-placeholder" role="img" aria-label="Место для изображения к главе"><span aria-hidden="true">＋</span><span>Место для изображения</span></span>'
    image_class = 'chapter-image' if has_image else 'chapter-image is-empty'
    return f'          <figure class="{image_class}" data-chapter="{html.escape(date, quote=True)}">{visual}</figure>'

def read_pages(with_kinds=False):
    """Pages as lists of (tag, text) blocks; with_kinds adds a third item: 'poem' for verse (lines starting with '>'), else ''."""
    source = SOURCE.read_text(encoding='utf-8')
    chunks = re.split(r'^## Страница (\d+)\s*\n', source, flags=re.M)
    pages = []
    for i in range(1, len(chunks), 2):
        number = int(chunks[i])
        body = re.sub(r'<!--.*?-->', '', chunks[i + 1], flags=re.S).strip()
        blocks = []
        for block in re.split(r'\n\s*\n', body):
            if block.startswith('### '):
                blocks.append(('h3', block[4:], '') if with_kinds else ('h3', block[4:]))
            elif all(line.startswith('>') for line in block.split('\n')):
                # A stanza of verse: each "> " line stays its own line.
                verse = '\n'.join(line[1:].strip() for line in block.split('\n'))
                blocks.append(('p', verse, 'poem') if with_kinds else ('p', verse))
            elif block.strip():
                blocks.append(('p', block, '') if with_kinds else ('p', block))
        pages.append((number, blocks))
    if not pages or [number for number, _ in pages] != list(range(1, len(pages) + 1)):
        raise ValueError('Нумерация в Markdown должна идти подряд, начиная с 1.')
    return pages

def build():
    pages = read_pages(with_kinds=True)
    images_path = ROOT / 'content/chapter-images.json'
    images = json.loads(images_path.read_text(encoding='utf-8')) if images_path.exists() else {}
    articles, toc, options = [], [], []
    for number, blocks in pages:
        headings = [text for tag, text, _ in blocks if tag == 'h3']
        dates = [h for h in headings if re.fullmatch(r'\d{1,2} [а-яё]+', h)]
        rendered = []
        for tag, text, kind in blocks:
            attributes = ' class="chapter-date"' if tag == 'h3' and text in dates else ' class="poem"' if kind == 'poem' else ''
            # A single line break inside a paragraph (dialogue, messages) stays a line break on the page.
            body = '<br>\n'.join(html.escape(line) for line in text.split('\n'))
            rendered.append(f'          <{tag}{attributes}>{body}</{tag}>')
            if tag == 'h3' and text in dates:
                rendered.append(chapter_image(text, images))
        content = '\n'.join(rendered)
        articles.append(f'''      <article class="book-page" id="page-{number}" aria-label="Страница {number}" tabindex="-1">
        <div class="page-content">
{content}
        </div>
        <a class="page-number" href="#page-{number}" aria-label="Ссылка на страницу {number}">{number:02d}</a>
      </article>''')
        for date in dates:
            toc.append(f'        <li><a href="#page-{number}">{html.escape(date)}</a></li>')
        options.append(f'            <option value="{number}">{number}</option>')
    template = (ROOT / 'templates/book.html').read_text(encoding='utf-8')
    asset_versions = {
        'BOOK_CSS_VERSION': hashlib.sha256((ROOT / 'assets/css/book.css').read_bytes()).hexdigest()[:12],
        'BOOK_JS_VERSION': hashlib.sha256((ROOT / 'assets/js/book.js').read_bytes()).hexdigest()[:12],
    }
    for key, value in {'PAGES': '\n'.join(articles), 'TOC': '\n'.join(toc), 'OPTIONS': '\n'.join(options), 'COUNT': str(len(pages)), **asset_versions}.items():
        template = template.replace('{{' + key + '}}', value)
    (ROOT / 'book').mkdir(exist_ok=True)
    (ROOT / 'book/index.html').write_text(template, encoding='utf-8')
    print(f'Готово: book/index.html — {len(pages)} страниц из авторского Markdown.')

if __name__ == '__main__':
    build()
