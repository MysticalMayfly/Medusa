"""Makes loading-standalone.html: the loading page in one file (styles, picture and font inside), so the Mac app can carry
it in its own bundle and never needs to read the Desktop folder. Run after changing loading.html, boot.css or the picture:
python3 build-loading.py  (then rebuild the Mac app with MysticalMayfly's app/build-projects.sh, or copy it into the bundle)."""
import base64, pathlib
here = pathlib.Path(__file__).parent
html = (here / 'loading.html').read_text()
css = (here / 'boot.css').read_text()
uri = 'data:image/webp;base64,' + base64.b64encode((here / 'medusa-portrait.webp').read_bytes()).decode()
font = base64.b64encode((here / 'fonts/3b58e8bdf772.woff2').read_bytes()).decode()
css = css.replace("url('medusa-portrait.webp')", f"url('{uri}')")
html = html.replace('url(fonts/3b58e8bdf772.woff2)', f'url(data:font/woff2;base64,{font})')
js = (here / 'boot.js').read_text()
html = html.replace('<script src="boot.js"></script>', f'<script>{js}</script>')
html = html.replace('<link rel="stylesheet" href="boot.css">', f'<style>{css}</style>').replace('src="medusa-portrait.webp"', f'src="{uri}"')
(here / 'loading-standalone.html').write_text(html)
print('wrote loading-standalone.html')
