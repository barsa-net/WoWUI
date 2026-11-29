#!/usr/bin/env python3
"""Condense Blizzard_APIDocumentationGenerated Lua tables into a compact text reference."""
import re, sys, os, glob

TOK = re.compile(r'''\s+|--\[\[.*?\]\]|--[^\n]*|"(?:\\.|[^"\\])*"|'(?:\\.|[^'\\])*'|-?\d+(?:\.\d+)?(?:[eE][-+]?\d+)?|0x[0-9a-fA-F]+|[A-Za-z_][\w.:]*|[{}=,;()]''', re.S)

def tokenize(s):
    out = []
    for m in TOK.finditer(s):
        t = m.group(0)
        if t.isspace() or t.startswith('--'):
            continue
        out.append(t)
    return out

class P:
    def __init__(self, toks): self.t, self.i = toks, 0
    def peek(self, k=0): return self.t[self.i + k] if self.i + k < len(self.t) else None
    def next(self): v = self.t[self.i]; self.i += 1; return v
    def value(self):
        t = self.next()
        if t == '{': return self.table()
        if t[0] in '"\'': return bytes(t[1:-1], 'utf-8').decode('unicode_escape') if '\\' in t else t[1:-1]
        if t == 'true': return True
        if t == 'false': return False
        if t == 'nil': return None
        try: return int(t, 0) if not re.search(r'[.eE]', t) or t.startswith('0x') else float(t)
        except ValueError: return ('expr', t)
    def table(self):
        d, arr = {}, []
        while self.peek() != '}':
            if re.match(r'[A-Za-z_]\w*$', self.peek() or '') and self.peek(1) == '=':
                k = self.next(); self.next(); d[k] = self.value()
            else:
                arr.append(self.value())
            if self.peek() in (',', ';'): self.next()
        self.next()
        if arr and not d: return arr
        if arr: d['__arr'] = arr
        return d

def parse_file(path):
    toks = tokenize(open(path, encoding='utf-8').read())
    # pattern: local NAME = { ... };  APIDocumentation:AddDocumentationTable(NAME);
    res = []
    i = 0
    while i < len(toks):
        if toks[i] == 'local' and toks[i + 2] == '=' and toks[i + 3] == '{':
            p = P(toks); p.i = i + 4
            t = p.table(); t.setdefault('Name', toks[i + 1]); res.append(t); i = p.i
        else:
            i += 1
    return res

def lit(v):
    if isinstance(v, tuple): return v[1]
    if isinstance(v, bool): return 'true' if v else 'false'
    if isinstance(v, str): return '"%s"' % v
    if v is None: return 'nil'
    return repr(v) if isinstance(v, float) else str(v)

def ftype(f):
    t = f.get('Type', '?')
    if t == 'cstring': t = 'string'
    if t == 'table' and 'InnerType' in f:
        it = 'string' if f['InnerType'] == 'cstring' else f['InnerType']
        t = it + '[]'
        if 'KeyType' in f: t = 'table<%s,%s>' % (f['KeyType'], it)
    elif t == 'table' and 'KeyType' in f:
        t = 'table<%s,?>' % f['KeyType']
    if 'Mixin' in f: t += '<' + f['Mixin'] + '>'
    if f.get('Nilable'): t += '?'
    return t

def field(f, with_default=True):
    s = '%s:%s' % (f['Name'], ftype(f))
    if with_default and 'Default' in f: s += '=' + lit(f['Default'])
    if f.get('StrideIndex'): s += ' (stride %s)' % f['StrideIndex']
    return s

def doc(o):
    d = o.get('Documentation')
    if not d: return ''
    if isinstance(d, list): d = ' '.join(str(x) for x in d)
    d = ' '.join(str(d).split())
    if len(d) > DOCMAX: d = d[:DOCMAX].rsplit(' ', 1)[0] + '...'
    return ' -- ' + d

DOCMAX = 160
FLAGS = [('IsProtectedFunction', 'protected'), ('HasRestrictions', 'restricted')]

def sig(o, prefix):
    args = ','.join(field(a) for a in o.get('Arguments', []) or [])
    rets = o.get('Returns', []) or []
    s = '%s%s(%s)' % (prefix, o['Name'], args)
    if rets: s += ' -> ' + ','.join(field(r, False) for r in rets)
    fl = [n for k, n in FLAGS if o.get(k)]
    if fl: s += ' [' + ','.join(fl) + ']'
    return s + doc(o)

def render(sysd):
    name = sysd.get('Name', '?')
    ns = sysd.get('Namespace')
    kind = sysd.get('Type')
    if kind == 'ScriptObject': header = '## object ' + name
    elif not ns: header = '## (global) ' + name
    else: header = '## ' + ns + ('' if name == ns.replace('C_', '') else ' (%s)' % name)
    if sysd.get('Environment') and sysd['Environment'] != 'All': header += ' [%s]' % sysd['Environment']
    api, types = [], []
    prefix = ':' if kind == 'ScriptObject' else ''
    for f in sysd.get('Functions', []) or []:
        api.append(sig(f, prefix))
    for e in sysd.get('Events', []) or []:
        pl = ','.join(field(a, False) for a in e.get('Payload', []) or [])
        api.append('EVENT %s(%s)' % (e.get('LiteralName', e['Name']), pl) + doc(e))
    for t in sysd.get('Tables', []) or []:
        tt = t.get('Type')
        if tt == 'Enumeration':
            fl = t.get('Fields', [])
            ev = [f.get('EnumValue') for f in fl]
            if ev and all(isinstance(v, int) for v in ev) and ev == list(range(ev[0], ev[0] + len(ev))):
                types.append('enum Enum.%s %d.. {%s}' % (t['Name'], ev[0], ','.join(f['Name'] for f in fl)) + doc(t))
            else:
                types.append('enum Enum.%s {%s}' % (t['Name'], ','.join('%s=%s' % (f['Name'], f.get('EnumValue')) for f in fl)) + doc(t))
        elif tt == 'Structure':
            types.append('struct %s {%s}' % (t['Name'], ','.join(field(f) for f in t.get('Fields', []))) + doc(t))
        elif tt == 'Constants':
            types.append('const %s {%s}' % (t['Name'], ','.join('%s=%s' % (v['Name'], lit(v.get('Value'))) for v in t.get('Values', []))))
        elif tt == 'CallbackType':
            api.append('callback %s(%s)' % (t['Name'], ','.join(field(a) for a in t.get('Arguments', []) or [])))
        elif tt == 'Secret':
            continue
        else:
            flds = t.get('Fields') or t.get('Values') or []
            types.append('%s %s {%s}' % ((tt or 'table').lower(), t['Name'], ','.join(field(f) for f in flds)))
    blk = lambda b: header + '\n' + '\n'.join(b) + '\n' if b else ''
    return blk(api), blk(types)

LEGEND = ("# 'type?' = nilable; 'T[]' = array table; 'T<Mixin>' = table with that mixin; string covers cstring.\n")

def main(src, outdir, build=''):
    systems = []
    for p in sorted(glob.glob(os.path.join(src, '*.lua'))):
        try:
            systems += parse_file(p)
        except Exception as e:
            print('FAILED', p, e, file=sys.stderr)
    def key(s):
        k = 2 if s.get('Type') == 'ScriptObject' else (0 if s.get('Namespace') else 1)
        return (k, (s.get('Namespace') or s.get('Name') or '').lower())
    rendered = [render(s) for s in sorted(systems, key=key)]
    b = (' build ' + build) if build else ''
    api_hdr = ("# WoW API: functions, events, callbacks (condensed from Blizzard_APIDocumentationGenerated%s)\n"
               "# '## C_X' sections: call as C_X.Func(...). '## (global) X' sections: global functions, call as Func(...). '## object X': methods, call as obj:Method(...).\n"
               "# Line format: Func(arg:type,opt:type?=default) -> ret:type [flags] -- doc\n"
               "# EVENT NAME(payload...) is the event string passed to frame:RegisterEvent. Flags: protected = secure/hardware-event only; restricted = has usage restrictions.\n"
               "# Types (structs, Enum.*) are defined in wow_api_types.txt.\n" % b) + LEGEND + "\n"
    ty_hdr = ("# WoW API: enums, structs, constants (condensed from Blizzard_APIDocumentationGenerated%s)\n"
              "# enum Enum.X {Name=value}  |  enum Enum.X N.. {A,B,C} means A=N, B=N+1, ...  Access as Enum.X.Name.\n"
              "# struct X {field:type,...} describes the table returned/accepted by functions in wow_api_functions.txt.\n" % b) + LEGEND + "\n"
    os.makedirs(outdir, exist_ok=True)
    with open(os.path.join(outdir, 'wow_api_functions.txt'), 'w', encoding='utf-8') as f:
        f.write(api_hdr + '\n'.join(r[0] for r in rendered if r[0]))
    with open(os.path.join(outdir, 'wow_api_types.txt'), 'w', encoding='utf-8') as f:
        f.write(ty_hdr + '\n'.join(r[1] for r in rendered if r[1]))
    print('systems:', len(systems))

if __name__ == '__main__':
    main(sys.argv[1], sys.argv[2], sys.argv[3] if len(sys.argv) > 3 else '')
