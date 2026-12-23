"""python3 -m unittest, depuis ce dossier."""
import tempfile
import unittest
from pathlib import Path

import ada_uml

SPEC = '''
with Ada.Finalization;
package Formes is
   type Couleur is (Rouge, 'x', Vert);
   --  Racine de la hiérarchie
   type Forme is abstract tagged private;
   type Forme_Access is access all Forme'Class;
   function Aire (F : Forme) return Float is abstract;
   type Affichable is limited interface;
   type Cercle is new Forme and Affichable with private;
   overriding function Aire (F : Cercle) return Float;
   type Mode is mod 2 ** 8 with Size => 8;
   subtype Petit is Integer range 1 .. 10;
   type Variante (C : Couleur := Rouge) is record
      case C is
         when Rouge => X, Y : Integer := (if True then 1 else 2);
         when others => null;
      end case;
   end record;
   generic
      type Element is private;
   package Listes is
      type Liste is array (Positive range <>) of Element;
   end Listes;
   type Noeud;
   type Lien is access Noeud;
   type Noeud is record
      Suivant : Lien;
   end record;
private
   type Forme is abstract tagged record
      Teinte : Couleur;
   end record;
   type Cercle is new Forme and Affichable with record
      Rayon : Float := 1.0;
   end record;
end Formes;
'''
BODY = '''
package body Formes is
   type Cache is record A : Integer; end record;
   function Aire (F : Cercle) return Float is
      C : Character := Character'('"');
   begin
      Bloc : declare
         type Local is range 1 .. 3;
      begin
         for I in 1 .. 2 loop
            if C = ';' then null; end if;
         end loop;
      end Bloc;
      return R : Float do R := F.Rayon; end return;
   end Aire;
   type Apres is new Integer;
end Formes;
'''
CHILD = '''
package Formes.Plus is
   type Disque is new Cercle with null record;
   package Entiers is new Listes (Couleur);
   type Boite is limited record
      L : Entiers.Liste (1 .. 2);
      F : access Forme'Class;
   end record;
   protected type Verrou is
      entry Prendre;
   private
      Libre : Boolean := True;
   end Verrou;
end Formes.Plus;
'''


class Tests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with tempfile.TemporaryDirectory() as d:
            for name, src in (("formes.ads", SPEC), ("formes.adb", BODY), ("formes-plus.ads", CHILD)):
                (Path(d) / name).write_text(src, encoding="utf-8")
            cls.d = ada_uml.analyse([d], "t")
        cls.t = {t["id"]: t for t in cls.d["types"]}
        cls.e = {(e["s"], e["k"], e["t"]) for e in cls.d["edges"]}

    def test_aucun_avertissement(self):
        self.assertEqual(self.d["diags"], [])

    def test_tous_les_types(self):
        self.assertEqual({k: t["k"] for k, t in self.t.items()}, {
            "Formes.Couleur": "enum", "Formes.Forme": "tagged", "Formes.Forme_Access": "access",
            "Formes.Affichable": "interface", "Formes.Cercle": "tagged", "Formes.Mode": "modular",
            "Formes.Petit": "subtype", "Formes.Variante": "record", "Formes.Listes.Liste": "array",
            "Formes.Noeud": "record", "Formes.Lien": "access", "Formes.Cache": "record",
            "Formes.Aire.Local": "integer", "Formes.Apres": "derived", "Formes.Plus.Disque": "tagged",
            "Formes.Plus.Boite": "record", "Formes.Plus.Verrou": "protected"})

    def test_abstraction_et_vues(self):
        self.assertEqual({k for k, t in self.t.items() if t["abs"]}, {"Formes.Forme", "Formes.Affichable"})
        f = self.t["Formes.Forme"]
        self.assertEqual((f["doc"], f["at"][0]["n"], f["at"][0]["v"]), ("Racine de la hiérarchie", "Teinte", "private"))
        self.assertTrue(f["op"][0]["abs"])
        self.assertEqual(len(self.t["Formes.Cercle"]["op"]), 1)
        self.assertEqual(self.t["Formes.Variante"]["at"][1]["w"], "C = Rouge")

    def test_relations(self):
        for r in (("Formes.Cercle", "inherit", "Formes.Forme"), ("Formes.Cercle", "realize", "Formes.Affichable"),
                  ("Formes.Plus.Disque", "inherit", "Formes.Cercle"), ("Formes.Forme_Access", "assoc", "Formes.Forme"),
                  ("Formes.Noeud", "assoc", "Formes.Lien"), ("Formes.Plus.Boite", "compose", "Formes.Listes.Liste"),
                  ("Formes.Plus.Boite", "use", "Formes.Couleur"), ("Formes.Plus.Boite", "assoc", "Formes.Forme")):
            self.assertIn(r, self.e)


if __name__ == "__main__":
    unittest.main()
