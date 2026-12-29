"""Extract one static drawing. Rebuild via a closed SVG grammar, never forward markup."""
import re
import xml.etree.ElementTree as ET


_NS = 'http://www.w3.org/2000/svg'
_SHAPES = {'path', 'circle', 'ellipse', 'rect', 'polyline', 'polygon', 'line'}
_PAINTS = {'linearGradient', 'radialGradient'}
_ALLOWED = _SHAPES | _PAINTS | {'svg', 'g', 'defs', 'clipPath', 'stop', 'title', 'desc'}
_COORDS = {
    'circle': 'cx cy r', 'ellipse': 'cx cy rx ry', 'rect': 'x y width height rx ry',
    'line': 'x1 x2 y1 y2', 'linearGradient': 'x1 x2 y1 y2',
    'radialGradient': 'cx cy r fx fy fr', 'stop': 'offset',
}
_GEOMETRY = {'path': ('d',), 'circle': ('r',), 'ellipse': ('rx','ry'),
             'rect': ('width','height'), 'line': ('x1','x2','y1','y2'),
             'polygon': ('points',), 'polyline': ('points',)}
_ENUM = {
    'fill-rule': ('nonzero', 'evenodd'), 'clip-rule': ('nonzero', 'evenodd'),
    'stroke-linejoin': ('round', 'bevel', 'miter', 'arcs', 'miter-clip'),
    'stroke-linecap': ('butt', 'round', 'square'), 'vector-effect': ('none', 'non-scaling-stroke'),
    'gradientUnits': ('userSpaceOnUse', 'objectBoundingBox'),
    'clipPathUnits': ('userSpaceOnUse', 'objectBoundingBox'),
    'spreadMethod': ('pad', 'reflect', 'repeat'),
    'shape-rendering': ('auto', 'crispEdges', 'geometricPrecision', 'optimizeSpeed'),
}
_NUM = re.compile(r'[+-]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[Ee][+-]?[0-9]+)?')
_ID = r'[a-zA-Z_0-9.-]{1,96}'
_REF = re.compile(r'url\(\s*#('+_ID+r')\s*\)')
_TRANSFORM = re.compile(r'\s*,?\s*(matrix|rotate|translate|skewX|skewY|scale)\s*\(([^()]*)\)')
_ARGC = {'matrix': (6,), 'translate': (1,2), 'rotate': (1,3), 'scale': (1,2),
         'skewX': (1,), 'skewY': (1,)}


def _number(n):
    if len(n) > 32 or abs(float(n)) > 1e6:
        raise ValueError('SVG 数字超出范围。')
    return float(n)


def _numbers(s, path=False):
    values = []
    start = 0
    sep = ' \t\r\n,' + ('MLHVCSQTAZmlhvcsqtaz' if path else '')
    for match in _NUM.finditer(s):
        if s[start:match.start()].strip(sep):
            raise ValueError('SVG 坐标格式无效。')
        values.append(_number(match.group()))
        start = match.end()
    if not values or s[start:].strip(sep):
        raise ValueError('SVG 坐标格式无效。')
    return values


def _transform(value):
    pos = 0
    for _ in range(12):
        match = _TRANSFORM.match(value, pos)
        if not match or len(_numbers(match[2])) not in _ARGC[match[1]]:
            return False
        pos = match.end()
        if pos == len(value):
            return True
    return False


def _color(s):
    if re.fullmatch(r'[a-zA-Z]{1,32}|#(?:[a-fA-F0-9]{3,4}|[a-fA-F0-9]{6}|[a-fA-F0-9]{8})', s):
        return True
    m = re.fullmatch(r'(?:rgba?|hsla?)\(([0-9.% ,+\-/]{1,100})\)', s)
    return m and len(_numbers(m[1].replace('%', '').replace('/', ' '))) in (3,4)


def _attr(tag, key, value):
    if not value or (len(value) > 2048 and key not in ('d', 'points')):
        return False
    if key in _ENUM:
        return value in _ENUM[key]
    if key in ('fill', 'stroke', 'color', 'stop-color'):
        return _color(value)
    if key in ('opacity','fill-opacity','stroke-opacity','stop-opacity','stroke-width',
               'stroke-dashoffset','stroke-miterlimit','pathLength') or key in _COORDS.get(tag,'').split():
        n = value.removesuffix('px').removesuffix('%')
        return _NUM.fullmatch(n) and _number(n) >= -1e6
    if key == 'stroke-dasharray':
        return value == 'none' or (len(value) < 512 and all(n == 0 or n >= .01 for n in _numbers(value)))
    if key in ('transform', 'gradientTransform'):
        return _transform(value)
    if key == 'preserveAspectRatio' and tag == 'svg':
        return re.fullmatch(r'none|x(?:Min|Mid|Max)Y(?:Min|Mid|Max)(?:\s+(?:meet|slice))?', value)
    if key == 'clip-path':
        return value == 'none'
    if key == 'd' and tag == 'path':
        return value.startswith(('M','m')) and len(_numbers(value, True)) >= 3
    if key == 'points' and tag in ('polygon','polyline'):
        length = len(_numbers(value))
        return length >= 4 and length % 2 == 0
    return False


def _viewport(attrib):
    if 'viewBox' in attrib:
        dims = _numbers(attrib['viewBox'])
    else:
        dims = [0,0]
        for key, default in [('width','960'), ('height','720')]:
            val = attrib.get(key, default).strip().removesuffix('px')
            if val == '100%':
                val = default
            if not _NUM.fullmatch(val):
                raise ValueError('SVG 尺寸无效。')
            dims.append(_number(val))
    if len(dims) != 4 or not all(1 <= v <= 16384 for v in dims[2:]):
        raise ValueError('SVG 画布无效。')
    return ' '.join(format(v, '.15g') for v in dims)


def sanitize(reply: str) -> str:
    """Return a standalone drawing or fail with a short message safe for history."""
    if not isinstance(reply, str) or not reply or len(reply) > 300_000:
        raise ValueError('绘图回复为空或超过 30 万字符。')
    starts = list(re.finditer(r'<svg(?=[\s/>])', reply, re.I))
    if len(starts) != 1:
        raise ValueError('需要一份完整的 SVG 作品。')
    text = reply[starts[0].start():]
    end = re.search(r'</svg\s*>', text)
    if not end:
        raise ValueError('SVG 未完整生成。')
    text = text[:end.end()]
    if ('<?' in text or re.search(r'<!\s*(?:ENTITY|DOCTYPE\s+svg\b)', reply, re.I)
            or re.search(r'<!(?!--)|&(?!(?:amp|lt|gt|quot|apos);)', text)):
        raise ValueError('拒绝含实体、文档声明或处理指令的 SVG。')
    # Bound namespace expansion before passing qualified names to the XML parser.
    if re.search(r"""\bxmlns(?::[^\s=]+)?\s*=\s*["'][^"']{256}""", text):
        raise ValueError('SVG 命名空间过长。')
    try:
        source = ET.fromstring(text)
    except (ET.ParseError, UnicodeError, RecursionError, OverflowError):
        raise ValueError('SVG XML 解析失败。') from None
    ids, refs = {}, []
    count = drawn = 0
    remaining = 220_000

    def rebuild(node, parent='', depth=0, hidden=False, clipping=False):
        nonlocal count, drawn, remaining
        count += 1
        if depth > 24 or count > 2200 or len(node.attrib) > 48:
            raise ValueError('SVG 元素过多或嵌套过深。')
        tag = node.tag.removeprefix('{'+_NS+'}')
        if (tag not in _ALLOWED or (tag == 'svg') != (depth == 0)
                or (parent in _PAINTS) != (tag == 'stop')
                or (parent in _SHAPES | {'stop'} and tag not in ('title','desc'))
                or (parent in ('title','desc'))
                or (clipping and tag not in _SHAPES | {'g','title','desc'})):
            raise ValueError('SVG 含不支持的元素，仅允许静态矢量图形。')
        hidden = hidden or tag in ('defs','clipPath')
        clipping = clipping or tag == 'clipPath'
        out = ET.Element(tag)
        if tag == 'svg':
            out.set('xmlns', _NS)
            out.set('viewBox', _viewport(node.attrib))
        if tag in ('title', 'desc'):
            out.text = (node.text or '')[:1000]
        elif (node.text or '').strip():
            raise ValueError('SVG 内有非图形内容。')
        if (node.tail or '').strip():
            raise ValueError('SVG 内有非图形内容。')
        if not hidden and any(k in node.attrib for k in _GEOMETRY.get(tag, ())):
            drawn += 1
        for key, raw in node.attrib.items():
            value = raw.strip()
            remaining -= len(raw)
            if remaining < 0:
                raise ValueError('SVG 属性过长。')
            if tag == 'svg' and key in ('width', 'height', 'viewBox', 'version', 'role', 'aria-label'):
                continue  # replace intrinsic sizes with a single normalized viewBox
            if key == 'id':
                if not re.fullmatch(_ID, value) or value in ids:
                    raise ValueError('SVG 标识符无效或重复。')
                ids[value] = tag
            elif key in ('fill','stroke','clip-path') and (ref := _REF.fullmatch(value)):
                if clipping or tag not in _SHAPES | {'g', 'svg'}:
                    raise ValueError('SVG 不允许嵌套资源引用。')
                refs.append((ref[1], {'clipPath'} if key == 'clip-path' else _PAINTS))
            elif not _attr(tag, key, value):
                raise ValueError('SVG 属性不支持，请仅使用静态绘图属性。')
            out.set(key, value)
        for child in node:
            out.append(rebuild(child, tag, depth+1, hidden, clipping))
        return out

    root = rebuild(source)
    if not drawn:
        raise ValueError('SVG 中没有可展示的几何图形。')
    if any(ids.get(ident) not in targets for ident, targets in refs):
        raise ValueError('SVG 仅允许引用图内定义的渐变和剪裁路径。')
    return ET.tostring(root, encoding='unicode')
