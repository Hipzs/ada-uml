#!/usr/bin/env python3
"""Analyse des sources Ada et génère une page HTML de diagrammes UML.

    python3 ada_uml.py CHEMIN [CHEMIN ...] -o uml.html

Aucune dépendance : bibliothèque standard de Python 3.9 ou plus. Le code Ada
n'est jamais exécuté ni envoyé où que ce soit ; il n'a pas besoin de compiler.

Étapes : lexer -> Parser (un par fichier) -> Model (fusion des vues, résolution
des noms, relations) -> JSON inséré dans gabarit.html.
"""
import argparse
import fnmatch
import json
import re
import sys
from pathlib import Path

EXTENSIONS = {".ads", ".adb", ".ada"}
SCALAR = {"enum", "integer", "modular", "float", "fixed"}
CLASSLIKE = {"tagged", "interface"}


# ---------------------------------------------------------------- Lexer

class Tok:
    __slots__ = ("k", "t", "l", "line", "pos", "end", "sp")

    def __init__(self, k, t, line, pos, end, sp):
        self.k, self.t, self.line, self.pos, self.end, self.sp = k, t, line, pos, end, sp
        self.l = t.lower() if k in ("id", "op") else "\0" + t   # une chaîne n'est jamais un mot-clé


# Mots réservés qui ne peuvent pas être le préfixe d'un attribut
RESERVED = set("""abs and begin case declare do else elsif exit for goto if in is loop mod not of or others out
    pragma raise range rem return reverse select then until when while with xor""".split())

LEX = re.compile(r"""
    (?P<ws>\s+) | (?P<com>--[^\n]*) | (?P<str>"(?:[^"\n]|"")*")
  | (?P<num>\d[\d_]*(?:\#[0-9A-Fa-f_.]+\#|(?:\.\d[\d_]*)?)(?:[eE][+-]?\d+)?)
  | (?P<id>[^\W\d]\w*)
  | (?P<op>=>|:=|\.\.|\*\*|/=|>=|<=|<<|>>|<>|[-+*/&|()\[\],.;:<>='@])
  | (?P<bad>.)
""", re.X)


def lex(src):
    """Renvoie (tokens, commentaires {ligne: texte seul sur sa ligne}, anomalies)."""
    toks, comments, bad = [], {}, []
    pos, line, sp, n = 0, 1, False, len(src)
    fresh = True                                    # aucun token encore sur cette ligne
    while pos < n:
        c = src[pos]
        if c == "'" and pos + 2 < n and src[pos + 2] == "'":
            p = toks[-1] if toks else None
            # Après un nom ou ')', l'apostrophe introduit un attribut : T'('a')
            if not (p and (p.k == "id" and p.l not in RESERVED or p.l in (")", "]"))):
                toks.append(Tok("char", src[pos:pos + 3], line, pos, pos + 3, sp))
                pos, sp, fresh = pos + 3, False, False
                continue
        if c == "#" and fresh:                      # directive de gnatprep
            e = src.find("\n", pos)
            pos = n if e < 0 else e
            continue
        m = LEX.match(src, pos)
        k, t = m.lastgroup, m.group()
        if k == "ws":
            if "\n" in t:
                line += t.count("\n")
                fresh = True
            sp = True
        elif k == "com":
            if fresh:
                comments[line] = t[2:].strip()
            sp = True
        elif k == "bad":
            bad.append((line, f"caractère inattendu {t!r}"))
        else:
            toks.append(Tok(k, t, line, pos, m.end(), sp))
            sp = fresh = False
        pos = m.end()
    toks.append(Tok("eof", "", line, n, n, False))
    return toks, comments, bad


# ---------------------------------------------------------------- Parser

class AdaError(Exception):
    pass


class Parser:
    """Descente récursive sur les déclarations ; les instructions sont sautées."""

    def __init__(self, src, file, out):
        self.src, self.file, self.out = src, file, out
        self.toks, self.comments, bad = lex(src)
        self.i = 0
        for line, msg in bad:
            self.diag(line, msg)

    # -- outils
    @property
    def cur(self):
        return self.toks[self.i]

    def at(self, *words):
        return self.toks[self.i].l in words

    def ahead(self, n=1):
        return self.toks[min(self.i + n, len(self.toks) - 1)].l

    def next(self):
        t = self.toks[self.i]
        if t.k == "eof":
            raise AdaError("fin de fichier inattendue")
        self.i += 1
        return t

    def accept(self, *words):
        if self.at(*words):
            self.i += 1
            return True
        return False

    def expect(self, word):
        if not self.accept(word):
            raise AdaError(f"« {word} » attendu, « {self.cur.t} » trouvé")

    def until(self, *stops):
        """Avance jusqu'à un des mots, hors parenthèses, sans le consommer."""
        start, depth = self.i, 0
        while True:
            t = self.cur
            if depth == 0 and t.l in stops:
                return self.toks[start:self.i]
            if t.l in ("(", "["):
                depth += 1
            elif t.l in (")", "]"):
                depth -= 1
                if depth < 0:
                    raise AdaError("parenthèse fermante inattendue")
            self.next()

    def end_stmt(self):
        self.until(";")
        self.next()

    def diag(self, line, msg):
        self.out["diags"].append({"file": self.file, "line": line, "msg": msg})

    def name(self):
        t = self.next()
        if t.k not in ("id", "str"):
            raise AdaError(f"nom attendu, « {t.t} » trouvé")
        s = t.t
        while self.at(".") and self.toks[self.i + 1].k in ("id", "str"):
            self.next()
            s += "." + self.next().t
        return s

    def aspects(self, *stops):
        if self.at("with"):
            self.until(*stops)

    def doc(self, first, last):
        """Commentaire collé avant la déclaration, sinon juste après."""
        def block(line, step):
            res = []
            while line in self.comments:
                res.append(self.comments[line])
                line += step
            return res[::step]
        lines = block(first - 1, -1) or block(last + 1, 1)
        text = " ".join(x for x in lines if x and not re.fullmatch(r"[-=*#\s]+", x))
        return text[:400]

    # -- unités de compilation
    def parse(self):
        withs, uses = [], []
        while self.cur.k != "eof":
            start = self.i
            try:
                if self.at("with", "limited") or (self.at("private") and self.ahead() in ("with", "limited")):
                    self.accept("private"), self.accept("limited"), self.expect("with")
                    withs.append(self.name())
                    while self.accept(","):
                        withs.append(self.name())
                    self.expect(";")
                elif self.at("use"):
                    uses += self.use()
                elif self.at("pragma"):
                    self.end_stmt()
                else:
                    self.unit(withs, uses)
                    withs, uses = [], []
            except AdaError as e:
                self.diag(self.cur.line, str(e))
                if self.i == start and self.cur.k != "eof":
                    self.i += 1
                self.recover()

    def recover(self):
        while self.cur.k != "eof" and not self.accept(";"):
            self.i += 1

    def unit(self, withs, uses):
        priv = self.accept("private")
        scope = ""
        if self.accept("separate"):
            self.expect("(")
            scope = self.name()
            self.expect(")")
        i = self.i
        if self.at("generic"):                      # le nom suit les paramètres formels
            while not (self.toks[i].l in ("package", "procedure", "function") and self.toks[i - 1].l != "with"):
                i += 1
                if i >= len(self.toks):
                    raise AdaError("unité générique incomplète")
        while self.toks[i].l in ("overriding", "not"):
            i += 1
        kind = self.toks[i].l
        if kind not in ("package", "procedure", "function", "task", "protected"):
            raise AdaError(f"unité de compilation attendue, « {self.toks[i].t} » trouvé")
        body = self.toks[i + 1].l == "body"
        keep, self.i = self.i, i + 1 + body
        uname = self.name()
        self.i = keep
        full = f"{scope}.{uname}" if scope else uname
        self.out["units"].append({"name": full, "kind": kind, "body": body or bool(scope) or
                                  (kind != "package" and self.file.lower().endswith(".adb")),
                                  "withs": withs, "file": self.file, "line": self.toks[i].line, "private": priv})
        self.out["uses"].setdefault(full.lower(), []).extend(uses)
        before = self.i
        self.decl(scope, "body" if scope else "public")
        if self.i == before:
            raise AdaError(f"unité illisible près de « {self.cur.t} »")

    def use(self):
        self.expect("use")
        if self.at("all", "type"):
            self.end_stmt()
            return []
        names = [self.name()]
        while self.accept(","):
            names.append(self.name())
        self.expect(";")
        return names

    # -- déclarations
    def decls(self, scope, vis):
        while not self.at("end", "begin", "private", "exception"):
            start = self.i
            try:
                self.decl(scope, vis)
            except AdaError as e:
                if self.cur.k == "eof":
                    raise
                self.diag(self.cur.line, str(e))
                if self.i == start:
                    self.i += 1
                self.recover()

    def decl(self, scope, vis):
        t = self.cur.l
        if t == "type":
            self.type_decl(scope, vis)
        elif t == "subtype":
            self.subtype_decl(scope, vis)
        elif t == "package":
            self.package(scope, vis)
        elif t == "generic":
            self.generic(scope, vis)
        elif t in ("procedure", "function", "overriding", "not"):
            self.subprogram(scope, vis)
        elif t in ("task", "protected"):
            self.concurrent(scope, vis)
        elif t == "entry":
            self.entry(scope, vis)
        elif t == "use":
            self.out["uses"].setdefault(scope.lower(), []).extend(self.use())
        elif t == "for":
            self.until(";", "record")
            if self.accept("record"):
                while not (self.at("end") and self.ahead() == "record"):
                    self.next()
            self.end_stmt()
        elif t == "pragma" or self.cur.k == "id":   # objets, constantes, exceptions...
            self.end_stmt()
        else:
            raise AdaError(f"déclaration attendue, « {self.cur.t} » trouvé")

    def package(self, scope, vis, formals=None):
        first = self.next()
        body = self.accept("body")
        name = self.name()
        full = f"{scope}.{name}" if scope else name
        self.aspects("is", ";")
        rec = {"name": full, "file": self.file, "line": first.line, "vis": vis, "generic": formals is not None,
               "formals": [text(f) for f in formals or []], "kind": "package"}
        if self.accept("renames"):
            self.out["renames"][full.lower()] = (self.name(), scope)
            self.end_stmt()
            return
        self.expect("is")
        if self.accept("separate"):
            self.end_stmt()
            return
        if self.accept("new"):
            gen = self.name()
            rec.update(kind="instance", of=gen, actuals=self.actuals(), scope=scope)
            self.end_stmt()
            self.out["packages"].append(rec)
            return
        if not body:
            rec["doc"] = self.doc(first.line, first.line)
            self.out["packages"].append(rec)
            if formals:
                names = {f[1].l for f in formals if f[0].l == "type"}
                self.out["formals"].setdefault(full.lower(), set()).update(names)
        self.decls(full, "body" if body and vis != "local" else vis)
        if self.accept("private"):
            self.decls(full, "private" if vis == "public" else vis)
        if self.accept("begin"):
            self.statements(full)
        else:
            self.expect("end")
            self.end_stmt()

    def actuals(self):
        """(A => X, Y) -> [(nom formel ou '', référence)]"""
        res = []
        if self.accept("("):
            while True:
                part = self.until(",", ")")
                key = ""
                if len(part) > 2 and part[1].l == "=>":
                    key, part = part[0].t, part[2:]
                res.append((key, ref(part)["name"] if part and part[0].k == "id" else ""))
                if self.next().l == ")":
                    break
        return res

    def generic(self, scope, vis):
        self.next()
        formals = []
        while not self.at("package", "procedure", "function"):
            part = self.until(";")
            self.next()
            if part and part[0].l not in ("pragma", "use"):
                formals.append(part)
        if self.at("package"):
            self.package(scope, vis, formals)
        else:
            self.subprogram(scope, "local")

    def params(self):
        res = []
        if not self.accept("("):
            return res
        while not self.accept(")"):
            names = [self.next().t]
            while self.accept(","):
                names.append(self.next().t)
            self.expect(":")
            self.accept("aliased")
            mode = "in" if self.accept("in") else ""
            if self.accept("out"):
                mode = (mode + " out").strip()
            part = self.until(";", ":=", ")", "with")
            self.until(";", ")")
            self.accept(";")
            res.append({"names": names, "mode": mode, "type": text(part), "ref": ref(part)})
        return res

    def subprogram(self, scope, vis, owner=None):
        over = ""
        if self.accept("not"):
            self.expect("overriding")
        elif self.accept("overriding"):
            over = "overriding"
        first = self.next()
        if first.l not in ("procedure", "function"):
            raise AdaError(f"sous-programme attendu, « {first.t} » trouvé")
        name = self.name()
        s = {"name": name, "kind": first.l, "scope": scope, "vis": vis, "over": bool(over), "line": first.line,
             "params": self.params(), "ret": "", "abstract": False}
        if self.accept("return"):
            part = self.until(";", "is", "with", "renames")
            s["ret"], s["retref"] = text(part), ref(part)
        self.aspects(";", "is")
        body = False
        if self.accept("is"):
            if self.at("abstract"):
                s["abstract"] = True
            elif not self.at("null", "separate", "new", "("):
                body = True
        (self.out["subs"] if owner is None else owner).append(s)
        if not body:
            self.end_stmt()
            return
        full = f"{scope}.{name}" if scope else name
        self.decls(full, "local")
        self.expect("begin")
        self.statements(full)

    def entry(self, scope, vis, owner=None):
        first = self.next()
        s = {"name": self.name(), "kind": "entry", "scope": scope, "vis": vis, "over": False, "line": first.line,
             "params": [], "ret": "", "abstract": False}
        if self.at("("):                            # famille d'entrées ou paramètres
            j, depth, colon = self.i, 0, False
            while True:
                l = self.toks[j].l
                depth += (l == "(") - (l == ")")
                colon |= l == ":"
                j += 1
                if depth == 0 or j >= len(self.toks):
                    break
            if not colon:
                self.i = j
            s["params"] = self.params()
        if owner is not None:
            owner.append(s)
        self.until(";", "is")
        if self.next().l == "is":
            self.decls(f"{scope}.{s['name']}", "local")
            self.expect("begin")
            self.statements(f"{scope}.{s['name']}")

    def statements(self, scope):
        """Saute les instructions, « begin » déjà consommé, jusqu'au « end ...; » associé."""
        depth, par = 1, 0
        while True:
            t = self.next()
            if t.l == "(":
                par += 1
            elif t.l == ")":
                par -= 1
            elif par:
                continue
            elif t.l == "end":
                self.end_stmt()
                depth -= 1
                if depth == 0:
                    return
            elif t.l == "declare":
                self.decls(scope, "local")
                self.expect("begin")
                depth += 1
            elif t.l in ("if", "case", "loop", "begin", "select", "do"):
                depth += 1

    # -- types
    def new_type(self, scope, vis, name, first, kind=""):
        return {"name": name, "scope": scope, "vis": vis, "kind": kind, "file": self.file, "line": first.line,
                "abstract": False, "limited": False, "opaque": False, "partial": False, "single": False,
                "parent": None, "ifaces": [], "disc": [], "fields": [], "literals": [], "ops": [],
                "target": None, "detail": "", "src": "", "doc": ""}

    def finish(self, ty, first):
        self.end_stmt()
        last = self.toks[self.i - 1]
        src = self.src[self.src.rfind("\n", 0, first.pos) + 1:last.end]
        lines = src.expandtabs(4).splitlines()
        cut = min(len(x) - len(x.lstrip()) for x in lines if x.strip())
        if len(lines) > 80:
            lines = lines[:80] + [" " * cut + "--  (suite omise)"]
        ty["src"] = "\n".join(x[cut:].rstrip() for x in lines)
        ty["doc"] = self.doc(first.line, last.line)
        self.out["types"].append(ty)

    def discriminants(self, ty):
        if self.at("(") and self.ahead() == "<>":
            self.until(";", "is")
        elif self.at("("):
            for p in self.params():
                for n in p["names"]:
                    ty["disc"].append({"name": n, "type": p["type"], "ref": p["ref"]})

    def type_decl(self, scope, vis):
        first = self.next()
        ty = self.new_type(scope, vis, self.name(), first)
        self.discriminants(ty)
        self.aspects("is", ";")
        if self.accept("is"):
            self.type_def(ty)
        else:
            ty.update(kind="incomplete", partial=True)
        self.finish(ty, first)

    def type_def(self, ty):
        c = self.cur.l
        if c == "(":
            self.next()
            ty["kind"] = "enum"
            ty["literals"] = [text(x) for x in split(self.until(")"), ",")]
            self.next()
        elif c in ("range", "mod", "digits", "delta"):
            part = self.until(";", "with")
            ty["kind"] = {"range": "integer", "mod": "modular", "digits": "float", "delta": "fixed"}[c]
            ty["detail"] = text(part)
        elif c == "array":
            head = self.until("of")
            self.next()
            self.accept("aliased")
            part = self.until(";", "with")
            ty.update(kind="array", target=ref(part), detail=f"{text(head)} of {text(part)}")
        elif c == "access" or (c == "not" and self.ahead() == "null"):
            part = self.until(";", "with")
            r = ref(part)
            ty.update(kind="access", target=r if r["name"] else None, detail=text(part))
        else:
            tagged = sync = False
            while self.at("abstract", "tagged", "limited", "synchronized", "task", "protected"):
                w = self.next().l
                if w in ("abstract", "limited"):
                    ty[w] = True
                tagged |= w == "tagged"
                if w in ("synchronized", "task", "protected"):
                    sync = True
                    ty["detail"] = w
            if self.accept("interface"):
                ty.update(kind="interface", abstract=True)
                while self.accept("and"):
                    ty["ifaces"].append(self.name())
            elif self.accept("new"):
                part = self.until("and", "with", ";")
                ty["parent"] = ref(part)["name"]
                while self.accept("and"):
                    ty["ifaces"].append(self.name())
                if self.at("with") and self.ahead() in ("record", "null", "private"):
                    self.next()
                    ty["kind"] = "tagged"
                    self.record_or_private(ty)
                else:
                    ty.update(kind="derived", detail=text(part))
            elif self.at("record", "null", "private"):
                ty["kind"] = "tagged" if tagged else "record"
                self.record_or_private(ty)
            elif self.at(";", "with") and tagged:
                ty.update(kind="tagged", partial=True)
            else:
                raise AdaError(f"définition du type {ty['name']} non reconnue près de « {self.cur.t} »")

    def record_or_private(self, ty):
        if self.accept("private"):
            ty.update(partial=True, opaque=True)
            if ty["kind"] == "record":
                ty["kind"] = "private"
        elif self.accept("null"):
            self.expect("record")
        else:
            self.expect("record")
            self.components(ty["fields"], "")
            self.expect("end")
            self.expect("record")

    def components(self, fields, variant):
        while not self.at("end", "when"):
            if self.accept("null"):
                self.expect(";")
            elif self.at("pragma"):
                self.end_stmt()
            elif self.accept("case"):
                sel = text(self.until("is"))
                self.next()
                while self.at("pragma"):
                    self.end_stmt()
                while self.accept("when"):
                    cond = f"{sel} = {text(self.until('=>'))}"
                    self.next()
                    self.components(fields, f"{variant}, {cond}" if variant else cond)
                self.expect("end")
                self.expect("case")
                self.expect(";")
            else:
                names = [self.next().t]
                while self.accept(","):
                    names.append(self.next().t)
                self.expect(":")
                self.accept("aliased")
                part = self.until(":=", ";", "with")
                default = ""
                if self.accept(":="):
                    default = text(self.until(";", "with"))
                self.end_stmt()
                for n in names:
                    fields.append({"name": n, "type": text(part), "ref": ref(part), "default": default, "when": variant})

    def subtype_decl(self, scope, vis):
        first = self.next()
        ty = self.new_type(scope, vis, self.name(), first, "subtype")
        self.expect("is")
        part = self.until(";", "with")
        ty.update(parent=ref(part)["name"], detail=text(part))
        self.finish(ty, first)

    def concurrent(self, scope, vis):
        first = self.next()
        kind = first.l
        if self.accept("body"):
            name = self.name()
            self.aspects("is", ";")
            self.expect("is")
            if self.accept("separate"):
                self.end_stmt()
                return
            self.decls(f"{scope}.{name}" if scope else name, "local")
            if self.accept("begin"):
                self.statements(f"{scope}.{name}" if scope else name)
            else:
                self.expect("end")
                self.end_stmt()
            return
        single = not self.accept("type")
        ty = self.new_type(scope, vis, self.name(), first, kind)
        ty.update(single=single, limited=True)
        self.discriminants(ty)
        self.aspects("is", ";")
        if self.accept("is"):
            if self.accept("new"):
                ty["ifaces"].append(self.name())
                while self.accept("and"):
                    ty["ifaces"].append(self.name())
                self.expect("with")
            v = "public"
            while not self.accept("end"):
                if self.accept("private"):
                    v = "private"
                elif self.at("pragma"):
                    self.end_stmt()
                elif self.at("for"):
                    self.decl(scope, "local")
                elif self.at("entry") or (self.at("overriding") and self.ahead() == "entry") or \
                        (self.at("not") and self.ahead(2) == "entry"):
                    while not self.at("entry"):
                        self.next()
                    self.entry(scope, v, ty["ops"])
                elif self.at("procedure", "function", "overriding", "not"):
                    self.subprogram(scope, v, ty["ops"])
                else:
                    names = [self.next().t]
                    while self.accept(","):
                        names.append(self.next().t)
                    self.expect(":")
                    self.accept("aliased")
                    part = self.until(":=", ";", "with")
                    default = text(self.until(";", "with")[1:]) if self.at(":=") else ""
                    self.end_stmt()
                    for n in names:
                        ty["fields"].append({"name": n, "type": text(part), "ref": ref(part),
                                             "default": default, "when": "", "vis": v})
        self.finish(ty, first)


def text(toks):
    return "".join((" " if t.sp and n else "") + t.t for n, t in enumerate(toks))


def split(toks, sep):
    res, depth = [[]], 0
    for t in toks:
        depth += (t.l == "(") - (t.l == ")")
        if t.l == sep and depth == 0:
            res.append([])
        else:
            res[-1].append(t)
    return [r for r in res if r]


def ref(toks):
    """Type désigné par une indication de sous-type : nom, accès ?, à l'échelle de la classe ?"""
    i, acc = 0, False
    while i < len(toks) and toks[i].l in ("not", "null", "access", "all", "constant", "aliased"):
        acc |= toks[i].l == "access"
        i += 1
    if i >= len(toks) or toks[i].k != "id" or toks[i].l in ("procedure", "function", "protected", "array"):
        return {"name": "", "access": acc, "cls": False}
    name = toks[i].t
    i += 1
    while i + 1 < len(toks) and toks[i].l == "." and toks[i + 1].k == "id":
        name += "." + toks[i + 1].t
        i += 2
    cls = i + 1 < len(toks) and toks[i].l == "'" and toks[i + 1].l == "class"
    return {"name": name, "access": acc, "cls": cls}


# ---------------------------------------------------------------- Modèle

class Model:
    def __init__(self, out):
        self.out = out
        self.types, self.by_id = [], {}
        self.merge_views()
        self.packages = {}
        for p in out["packages"]:
            self.packages.setdefault(p["name"].lower(), p)
        self.edges, self.seen_edges, self.externals = [], {}, {}
        self.attach_operations()
        self.build_edges()
        self.unify_externals()

    def unify_externals(self):
        """« Root_Storage_Pool » et « System.Storage_Pools.Root_Storage_Pool » : même type."""
        for uid, x in list(self.externals.items()):
            if "." not in x["name"]:
                same = [y for y in self.externals.values() if y["name"].lower().endswith("." + x["name"].lower())]
                if len(same) == 1:
                    for e in self.edges:
                        if e["t"].lower() == uid:
                            e["t"] = same[0]["id"]
                    del self.externals[uid]

    def merge_views(self):
        """Réunit vue partielle (incomplète, private) et vue complète d'un même type."""
        rank = {"public": 0, "private": 1, "body": 2, "local": 3}
        # Spécifications avant corps : la vue partielle est toujours rencontrée en premier.
        order = sorted(self.out["types"], key=lambda t: rank[t["vis"]])
        for t in order:
            key = f"{t['scope']}.{t['name']}" if t["scope"] else t["name"]
            old = self.by_id.get(key.lower())
            if old and old["partial"]:
                old["partial"] = t["partial"]
                for f in t["fields"]:
                    f.setdefault("vis", "private" if old["opaque"] or t["vis"] != "public" else "public")
                hidden = old["opaque"]
                for k in ("fields", "literals", "ops", "target", "detail"):
                    old[k] = t[k] or old[k]
                old["disc"] = old["disc"] or t["disc"]
                old["parent"] = t["parent"] or old["parent"]
                old["ifaces"] += [i for i in t["ifaces"] if i.lower() not in {x.lower() for x in old["ifaces"]}]
                old["kind"] = old["kind"] if old["kind"] in CLASSLIKE else t["kind"]
                for k in ("abstract", "limited", "opaque"):
                    old[k] = old[k] or t[k]
                if not hidden:                      # simple annonce : seule la définition compte
                    old.update(file=t["file"], line=t["line"], src=t["src"])
                else:
                    old["src"] += f"\n\n--  Vue complète, {t['file']}:{t['line']}\n" + t["src"]
                old["doc"] = old["doc"] or t["doc"]
                continue
            uid, n = key, 2
            while uid.lower() in self.by_id:
                uid, n = f"{key}#{n}", n + 1
            t["id"] = uid
            self.by_id[uid.lower()] = t
            self.types.append(t)

    # -- résolution de noms
    def scopes(self, scope):
        parts = scope.lower().split(".") if scope else []
        return [".".join(parts[:n]) for n in range(len(parts), 0, -1)] + [""]

    def lookup(self, name, scope, table):
        name = name.lower()
        chain = self.scopes(scope)
        for s in chain:
            q = f"{s}.{name}" if s else name
            if q in table:
                return q
            if s and name in self.out["formals"].get(s, ()):
                return None
        for s in chain:
            for u in self.out["uses"].get(s, ()):
                # « use B » peut lui-même être relatif à une unité englobante
                for base in chain:
                    q = f"{base}.{u}.{name}".lower() if base else f"{u}.{name}".lower()
                    if q in table:
                        return q
        return None

    def resolve(self, name, scope, depth=0):
        """-> (type du projet ou None, instance générique traversée ou None)"""
        if not name or depth > 8:
            return None, None
        q = self.lookup(name, scope, self.by_id)
        if q:
            return self.by_id[q], None
        # Nom qualifié (ou visible par « use ») à travers un renommage ou une instance
        cands = []
        if "." in name:
            pre, last = name.rsplit(".", 1)
            cands.append((pre, last))
        else:
            for s in self.scopes(scope):
                cands += [(u, name) for u in self.out["uses"].get(s, ())]
        for pre, last in cands:
            r = self.lookup(pre, scope, self.out["renames"])
            if r:
                target, where = self.out["renames"][r]
                if target.lower() != pre.lower():
                    t, inst = self.resolve(f"{target}.{last}", where or scope, depth + 1)
                    if t or inst:
                        return t, inst
            p = self.lookup(pre, scope, self.packages)
            if p and self.packages[p]["kind"] == "instance":
                inst = self.packages[p]
                g = self.lookup(inst["of"], inst["scope"], self.packages)
                t = self.by_id.get(f"{g}.{last}".lower()) if g else None
                if t or "." in name:
                    return t, inst
        return None, None

    def base_kind(self, t):
        for _ in range(12):
            if t["kind"] not in ("subtype", "derived"):
                return t["kind"]
            p, _i = self.resolve(t["parent"], t["scope"])
            if not p or p is t:
                return "scalar"
            t = p
        return "scalar"

    # -- opérations primitives
    def attach_operations(self):
        for s in sorted(self.out["subs"], key=lambda s: s["vis"] == "body"):
            if s["vis"] == "local" or (s["vis"] == "body" and not s["over"]):
                continue
            refs = [p["ref"] for p in s["params"]] + ([s["retref"]] if s.get("retref") else [])
            found = []
            for r in refs:
                t, inst = self.resolve(r["name"], s["scope"])
                if t and not inst and t["scope"].lower() == s["scope"].lower() and t["vis"] != "local":
                    found.append((t, r["cls"]))
            own = [t for t, c in found if t["kind"] in CLASSLIKE and not c]
            wide = [t for t, c in found if c]
            if own:
                t, s["cls"] = own[0], False
            elif wide:
                t, s["cls"] = wide[0], True
            elif found:
                t = found[0][0]
            else:
                continue
            if s["vis"] == "body" and any(o["name"].lower() == s["name"].lower() for o in t["ops"]):
                continue
            t["ops"].append(s)

    # -- relations
    def edge(self, s, t, kind, label="", mult=""):
        key = (s, t, kind)
        if key in self.seen_edges:
            e = self.seen_edges[key]
            if label and label not in e["l"]:
                e["l"].append(label)
            e["m"] = e["m"] or mult
            return
        self.seen_edges[key] = e = {"s": s, "t": t, "k": kind, "l": [label] if label else [], "m": mult}
        self.edges.append(e)

    def parent_id(self, name, scope):
        t, inst = self.resolve(name, scope)
        if t:
            return t["id"]
        if inst:
            name = f"{inst['of']}.{name.rsplit('.', 1)[-1]}"
        uid = "ext:" + name
        self.externals[uid.lower()] = {"id": uid, "name": name}
        return uid

    def link(self, t, r, label, mult=""):
        """Relie t au type d'un de ses composants."""
        target, inst = self.resolve(r["name"], t["scope"])
        if inst:                                    # conteneur : on relie aussi au type contenu
            for _key, actual in inst["actuals"]:
                a, _i = self.resolve(actual, inst["scope"])
                if a:
                    self.edge(t["id"], a["id"], self.link_kind(a, r["access"]), label, "*")
        if target:
            self.edge(t["id"], target["id"], self.link_kind(target, r["access"]), label, mult)

    def link_kind(self, target, access):
        k = self.base_kind(target)
        if access or k == "access":
            return "assoc"
        return "use" if k in SCALAR or k == "scalar" else "compose"

    def build_edges(self):
        for t in self.types:
            sc = t["scope"]
            if t["kind"] == "subtype":
                p, _ = self.resolve(t["parent"], sc)
                if p and p is not t:
                    self.edge(t["id"], p["id"], "subtype")
            elif t["kind"] == "derived":
                p, _ = self.resolve(t["parent"], sc)
                if p and p is not t:
                    self.edge(t["id"], p["id"], "derive")
            elif t["parent"]:
                self.edge(t["id"], self.parent_id(t["parent"], sc), "inherit")
            for i in t["ifaces"]:
                self.edge(t["id"], self.parent_id(i, sc), "inherit" if t["kind"] == "interface" else "realize")
            for f in t["disc"] + t["fields"]:
                self.link(t, f["ref"], f["name"])
            if t["target"]:
                if t["kind"] == "access":
                    self.link(t, {**t["target"], "access": True}, "")
                else:
                    self.link(t, t["target"], "", "*")

    # -- paquetages
    def package_graph(self):
        nodes, edges = {}, {}
        for p in self.out["packages"]:
            if p["vis"] == "local":
                continue
            nodes.setdefault(p["name"].lower(), {k: p.get(k) for k in
                             ("name", "file", "line", "generic", "kind", "formals", "doc", "of")} | {"ext": []})
        for u in self.out["units"]:
            if u["kind"] in ("procedure", "function") and "." not in u["name"]:
                nodes.setdefault(u["name"].lower(), {"name": u["name"], "file": u["file"], "line": u["line"],
                                                     "generic": False, "kind": u["kind"], "formals": [], "doc": "",
                                                     "of": None, "ext": []})

        def nearest(name):
            for s in self.scopes(name)[:-1]:
                if s in nodes:
                    return s
            return None

        for u in self.out["units"]:
            src = nearest(u["name"])
            for w in u["withs"]:
                w = self.out["renames"].get(w.lower(), (w,))[0]
                dst = w.lower() if w.lower() in nodes else None
                if src and dst and src != dst:
                    e = edges.setdefault((src, dst, "with"), {"body": True})
                    e["body"] = e["body"] and u["body"]
                elif src and not dst and w not in nodes[src]["ext"]:
                    nodes[src]["ext"].append(w)
        for key, n in nodes.items():
            up = nearest(key.rsplit(".", 1)[0]) if "." in key else None
            if up:
                edges[(key, up, "child")] = {"body": False}
            if n["kind"] == "instance":
                g = self.lookup(n["of"], self.packages[key]["scope"], nodes)
                if g:
                    edges[(key, g, "bind")] = {"body": False}
        return (list(nodes.values()), [{"s": nodes[s]["name"], "t": nodes[t]["name"], "k": k, "body": v["body"]}
                                       for (s, t, k), v in edges.items()])

    # -- export
    def export(self, title, files, link=""):
        def sig(o):
            ps = "; ".join(", ".join(p["names"]) + " : " + (p["mode"] + " " if p["mode"] else "") + p["type"]
                           for p in o["params"])
            return (f" ({ps})" if ps else "") + (f" return {o['ret']}" if o["ret"] else "")

        types = []
        for t in self.types:
            default = "public" if t["vis"] == "public" else "private"
            types.append({
                "id": t["id"], "n": t["name"], "p": t["scope"], "k": t["kind"], "v": t["vis"], "f": t["file"],
                "ln": t["line"], "abs": t["abstract"], "lim": t["limited"], "opq": t["opaque"], "one": t["single"],
                "d": t["detail"], "src": t["src"], "doc": t["doc"], "lit": t["literals"],
                "at": [{"n": x["name"], "t": x["type"], "v": "public", "disc": True} for x in t["disc"]] +
                      [{"n": x["name"], "t": x["type"], "v": x.get("vis", default), "def": x["default"], "w": x["when"]}
                       for x in t["fields"]],
                "op": [{"n": o["name"], "s": sig(o), "v": "public" if o["vis"] == "public" else "private",
                        "abs": o["abstract"], "ov": o["over"], "cls": o.get("cls", False), "e": o["kind"] == "entry"}
                       for o in t["ops"]]})
        pkgs, pedges = self.package_graph()
        return {"title": title, "link": link, "files": files, "types": types, "ext": list(self.externals.values()),
                "edges": self.edges, "pkgs": pkgs, "pedges": pedges, "diags": self.out["diags"]}


# ---------------------------------------------------------------- Programme

def read(path):
    raw = path.read_bytes()
    try:
        return raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        return raw.decode("latin-1")


def collect(paths, exclude):
    for root in paths:
        root = Path(root)
        if not root.exists():
            sys.exit(f"Introuvable : {root}")
        base = root if root.is_dir() else root.parent
        for f in sorted(root.rglob("*")) if root.is_dir() else [root]:
            rel = f.relative_to(base).as_posix()
            if f.is_file() and f.suffix.lower() in EXTENSIONS and not any(
                    fnmatch.fnmatch(rel, m) or m in rel.split("/") for m in exclude):
                yield f, rel


def analyse(paths, title="", exclude=(), link=""):
    out = {"types": [], "subs": [], "packages": [], "units": [], "uses": {}, "renames": {}, "formals": {}, "diags": []}
    n = 0
    for f, rel in collect(paths, exclude):
        n += 1
        Parser(read(f), rel, out).parse()
    return Model(out).export(title, n, link)


def page(data):
    here = Path(__file__).resolve().parent
    blob = json.dumps(data, ensure_ascii=False, separators=(",", ":")).replace("<", "\\u003c")
    esc = data["title"].replace("&", "&amp;").replace("<", "&lt;")
    html = (here / "gabarit.html").read_text(encoding="utf-8")
    parts = {"@@TITRE@@": esc, "@@DAGRE@@": (here / "dagre.min.js").read_text(encoding="utf-8"), "@@DONNEES@@": blob}
    return re.sub("@@(?:TITRE|DAGRE|DONNEES)@@", lambda m: parts[m.group()], html)


def main():
    ap = argparse.ArgumentParser(description="Diagrammes UML à partir de sources Ada.")
    ap.add_argument("chemins", nargs="+", help="dossiers ou fichiers .ads / .adb / .ada")
    ap.add_argument("-o", "--sortie", default="uml.html", help="page HTML à écrire (défaut : uml.html)")
    ap.add_argument("--titre", default="", help="nom affiché du projet")
    ap.add_argument("--exclure", action="append", default=[], metavar="MOTIF",
                    help="nom de dossier ou motif à ignorer, répétable (ex. tests, '*_test.ads')")
    ap.add_argument("--lien", default="", metavar="URL",
                    help="adresse du code en ligne, avec {fichier} et {ligne}, pour rendre les sources cliquables")
    ap.add_argument("--json", metavar="FICHIER", help="écrit aussi le modèle extrait en JSON")
    a = ap.parse_args()
    data = analyse(a.chemins, a.titre or Path(a.chemins[0]).resolve().name, a.exclure, a.lien)
    if not data["files"]:
        sys.exit("Aucun fichier Ada (.ads, .adb, .ada) trouvé.")
    Path(a.sortie).write_text(page(data), encoding="utf-8")
    if a.json:
        Path(a.json).write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    for d in data["diags"]:
        print(f"attention : {d['file']}:{d['line']} : {d['msg']}", file=sys.stderr)
    n_abs = sum(t["abs"] for t in data["types"])
    print(f"{data['files']} fichiers, {len(data['types'])} types dont {n_abs} abstraits, "
          f"{len(data['edges'])} relations, {len(data['diags'])} avertissements -> {a.sortie}")


if __name__ == "__main__":
    main()
