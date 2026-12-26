"""A clear rounded lens over an internal, opaque window texture.

Only the curved rim needs a second sample. The flat part has no pixels at
all in the overlay, so the underlying artwork stays sharp and unmodified.
"""
from functools import lru_cache

import numpy as np
from PySide6.QtGui import QImage


@lru_cache(maxsize=2)
def field(dark):
    """Opaque diffuse light. Keep all high-frequency reflections on the controls."""
    w, h = 1440, 960
    x = np.linspace(0., 1., w, dtype='f')
    y = np.linspace(0., 1., h, dtype='f')[:, None]
    # A broad cool skylight on each side. No ridges crossing the text.
    left = np.exp(-((x+.08)/.65)**2-((y-.57)/.72)**2)
    right = np.exp(-((x-1.06)/.59)**2-((y-.20)/.71)**2)
    if dark:
        base, blue, aqua = (17, 21, 31), (12, 20, 39), (6, 26, 28)
    else:
        base, blue, aqua = (246, 247, 252), (-39, -22, 1), (-40, -6, -7)
    img = QImage(w, h, QImage.Format_RGB32)
    pixels = np.ndarray((h, w, 4), np.uint8, buffer=img.bits())
    pixels[:, :, 3] = 255
    for i in range(3):
        pixels[:, :, 2-i] = base[i]+left*blue[i]+right*aqua[i]+.5
    return img


def _border(w, h, n):
    """Coordinates in four non-overlapping strips, not a full-screen mesh."""
    n = min(n, (min(w, h)+1)//2)
    if 2*n >= min(w, h):
        y, x = np.indices((h, w), dtype=np.int32)
        return x.ravel(), y.ravel()
    y, x = np.indices((n, w), dtype=np.int32)
    v, u = np.indices((h-2*n, n), dtype=np.int32)
    return (np.concatenate((x.ravel(), x.ravel(), u.ravel(), (w-1-u).ravel())),
            np.concatenate((y.ravel(), (h-1-y).ravel(), (n+v).ravel(), (n+v).ravel())))


@lru_cache(maxsize=14)
def _profile(w, h, radius, scale, kind, dark):
    """Inverse ray displacement and directional lighting in physical pixels."""
    # Width of the curved shoulder and optical thickness, in logical pixels.
    width, depth = {'panel': (13., 23.), 'key': (6., 8.5), 'pill': (7., 10.5),
                    'thumb': (5., 6.), 'action': (8., 13.)}[kind]
    b = min(width*scale, radius-.5)
    x, y = _border(w, h, int(radius)+2)
    a = x.astype('f')+.5-w*.5
    c = y.astype('f')+.5-h*.5
    # Signed distance and outward unit normal of a rounded rectangle.
    u = np.maximum(np.abs(a)-(w*.5-radius), 0.)
    v = np.maximum(np.abs(c)-(h*.5-radius), 0.)
    norm = np.hypot(u, v)
    d = radius-norm
    keep = (d > -.5) & (d < b)
    x, y, d = x[keep], y[keep], d[keep]
    nx = np.copysign(u[keep]/norm[keep], a[keep])
    ny = np.copysign(v[keep]/norm[keep], c[keep])
    # Snell's law for a ray entering a convex shoulder from air into glass.
    # The surface normal rotates smoothly back to vertical towards the centre.
    si = np.clip(1.-d/b, 0., 1.)**1.55
    ci = np.sqrt(1.-si*si)
    st = si/1.49
    ct = np.sqrt(1.-st*st)
    bend = (si*ct-ci*st)/(ci*ct+si*st)
    shift = (depth*scale+b*ci)*bend
    sx, sy = x-nx*shift, y-ny*shift
    # Sky reflection at grazing angles, plus a narrow caustic below.
    alignment = -.56*nx-.83*ny
    sun = np.maximum(alignment, 0.)**3
    bounce = np.maximum(-alignment, 0.)**4
    edge = np.maximum(d/scale, 0.)
    fresnel = .04+.96*(1.-ci)**5
    shine = ((.10+.77*sun+.46*bounce)*np.exp(-edge*2.25)
             + (.09+.23*sun+.17*bounce)*fresnel
             + (.026*sun+.058*bounce)*np.exp(-((edge-1.8)/1.1)**2))
    shine *= np.minimum(1., si*5.)
    np.minimum(shine, .93, out=shine)
    if dark:
        shine *= .39
    shade = (.022+.074*(1.-sun))*si**2
    if kind == 'panel':
        shade *= .76
    gain = (1.-shade)*(1.-shine)
    alpha = np.minimum(np.clip(d+.5, 0., 1.), np.clip(b-d, 0., 1.))
    return x, y, sx.astype('f'), sy.astype('f'), gain*alpha, shine*alpha*255, alpha*255


def refract(texture, rect, radius, kind, dark, scale, compression=0.):
    """Return a premultiplied BGRA rim, aligned to rect in scene coordinates."""
    scale = round(min(1.5 if kind == 'panel' else 2., scale), 3)
    w, h = round(rect.width()*scale), round(rect.height()*scale)
    if min(w, h) < 5 or texture.isNull():
        return QImage()
    r = max(2., min(round(radius*scale, 2), w*.5, h*.5))
    x, y, sx, sy, gain, shine, alpha = _profile(w, h, r, scale, kind, dark)
    if compression:
        # A flattened lens has a shorter path through the material. Change the
        # sampling coordinates, leaving labels at their original resolution.
        delta = .46*min(1., max(0., compression))
        sx = sx+(x-sx)*delta
        sy = sy+(y-sy)*delta
    src = texture.toImage()
    if src.format() not in (QImage.Format_ARGB32_Premultiplied, QImage.Format_RGB32):
        src = src.convertToFormat(QImage.Format_ARGB32_Premultiplied)
    ratio = src.devicePixelRatio()
    # The source is shared. Never grab a window while handling its paint event.
    raw = np.ndarray((src.height(), src.width(), 4), np.uint8, buffer=src.constBits(),
                     strides=(src.bytesPerLine(), 4, 1))
    px = ((sx+.5)*(ratio/scale)+rect.x()*ratio-.5).clip(0, src.width()-1)
    py = ((sy+.5)*(ratio/scale)+rect.y()*ratio-.5).clip(0, src.height()-1)
    if ratio >= 1.5 and kind != 'thumb':
        # The backdrop already has multiple samples per DIP. Pulling packed
        # RGB pixels once keeps resize and button presses off the slow path.
        rgb = raw[np.rint(py).astype(np.int32), np.rint(px).astype(np.int32), :3]
    else:
        x0, y0 = px.astype(np.int32), py.astype(np.int32)
        x1, y1 = np.minimum(x0+1, src.width()-1), np.minimum(y0+1, src.height()-1)
        fx, fy = (px-x0).astype('f')[:, None], (py-y0).astype('f')[:, None]
        rgb = ((raw[y0, x0, :3]*(1.-fx)+raw[y0, x1, :3]*fx)*(1.-fy)
               + (raw[y1, x0, :3]*(1.-fx)+raw[y1, x1, :3]*fx)*fy)
    out = QImage(w, h, QImage.Format_ARGB32_Premultiplied)
    out.fill(0)
    pixels = np.ndarray((h, w, 4), np.uint8, buffer=out.bits())
    pixels[y, x, :3] = (rgb*gain[:, None]+shine[:, None]+.5).clip(0, 255)
    pixels[y, x, 3] = alpha+.5
    out.setDevicePixelRatio(scale)
    return out
